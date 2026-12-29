"""Synthetic reproductions of remaining PR #4 review findings."""
from decimal import Decimal as D
import copy
import unittest
from unittest.mock import patch

from baen_economy.materials import MaterialsError, run_materials
from baen_economy.gm_packet_validation import validate_materials_inputs
from test_materials import request, lot, process, harvest, cohort, sale, event
from test_industrial_contracts import fixture, opened, delivery, pay
from test_materials_acceptance import month
from test_procurement import opening, controls, plan, demand, product, current


class ReviewFollowup(unittest.TestCase):
    def test_E4_finite_input_cannot_make_renewable_output(self):
        ev = process()
        ev['outputs'][0]['per_batch'] = '1000000'
        ev['outputs'][0]['lot'].update(grade='G1', renewable=True)
        r = request([ev]); r['opening_lots'] = [lot(q='2', reserved='0', flow='FR', grade='G4')]
        with self.assertRaisesRegex(MaterialsError, 'finite.*renewable'):
            run_materials(r)

    def test_E4_oversized_same_unit_recipe_disclosed(self):
        ev = process(); ev['outputs'][0]['per_batch'] = '1000000'
        r = request([ev]); r['opening_lots'] = [lot(q='2', reserved='0', flow='FR', grade='G4')]
        result = run_materials(r)
        receipt = result['periods'][0]['entries'][0]
        self.assertIn('unverified_same_unit_yield', receipt.get('warnings', []))

    def test_E4_explicit_yield_limit_and_losses_enforced(self):
        ev=process(); ev['outputs'][0]['per_batch']='.75'
        ev.update(yield_limits={'g':'.8'},losses={'g':'.25'},yield_authority='qualified-spec')
        out=run_materials(request([ev]))
        receipt=out['periods'][0]['entries'][0]
        self.assertEqual(receipt['losses'],{'g':'.25'})
        ev['outputs'][0]['per_batch']='.81'
        with self.assertRaisesRegex(MaterialsError,'yield exceeds'): run_materials(request([ev]))
        ev['outputs'][0]['per_batch']='.75'; ev['losses']['g']='.1'
        with self.assertRaisesRegex(MaterialsError,'loss do not balance'): run_materials(request([ev]))

    def test_E5_contract_grade_and_release_must_match(self):
        for fields in [dict(grade='G4', release='C1'), dict(grade='G2', release='C0')]:
            r = fixture(month(1,[opened(quantity='4', unit_price='10', agreement='G4 fibre', **fields), delivery(1,'ship','4')]))
            r['opening_lots'][0]['grade'] = 'G1' if fields['grade']=='G4' else 'G2'
            with self.assertRaisesRegex(MaterialsError, 'contract (grade|release)'):
                run_materials(r)

    def test_E5_nonconforming_goods_may_be_rejected_not_earned(self):
        r=fixture(month(1,[opened(grade='G4',release='C1'),delivery(1,'ship','0','2')]))
        out=run_materials(r)['periods'][0]
        self.assertEqual(D(out['state']['contracts'][0]['earned']),D('0'))
        hold=next(l for l in out['state']['lots'] if l['id']=='ship-quarantine')
        self.assertEqual(hold['release'],'Q')
        self.assertEqual(D(hold['quantity']),D('2'))

    def test_E6_sale_explicit_rounding_required(self):
        for amount in ['4.16','4.17','4.1625']:
            r = request([sale(quantity='1.25', unit_price='3.33', collected=amount)])
            with self.assertRaises(MaterialsError): run_materials(r)
        r = request([sale(quantity='1.25', unit_price='3.33', collected='4.16', invoice_rounding='half_even', rounding_authority='signed-invoice')])
        self.assertEqual(D(run_materials(r)['periods'][0]['financial']['gross']), D('4.16'))
        r['periods'][0]['events'][0]['collected']='4.17'
        with self.assertRaises(MaterialsError): run_materials(r)
        r = request([sale(quantity='3.333', unit_price='.10', collected='.33', invoice_rounding='half_even', rounding_authority='signed-invoice')])
        self.assertEqual(D(run_materials(r)['periods'][0]['financial']['gross']), D('.33'))

    def test_E6_cumulative_invoice_true_up(self):
        r = fixture(month(1,[opened(quantity='2.5', unit_price='3.33', invoice_rounding='half_even', rounding_authority='signed-invoice'), pay(1,'advance','8.32'),delivery(1,'ship1','1.25')]), month(2,[delivery(2,'ship2','1.25')]))
        out = run_materials(r)
        self.assertEqual([D(p['financial']['gross']) for p in out['periods']], [D('4.16'), D('4.16')])
        self.assertEqual(D(out['periods'][-1]['state']['contracts'][0]['earned']), D('8.32'))
        # Three half-cent installments: signed total = 0.02, not 0.00.
        r = fixture(month(1,[opened(quantity='.15',unit_price='.10',invoice_rounding='half_even',rounding_authority='signed-invoice'),pay(1,'advance','.02'),delivery(1,'ship1','.05')]), month(2,[delivery(2,'ship2','.05')]), month(3,[delivery(3,'ship3','.05')]))
        self.assertEqual([D(p['financial']['gross']) for p in run_materials(r)['periods']], [D('0'),D('.01'),D('.01')])

    def test_E14_two_harvests_one_cohort_no_dice(self):
        ev = harvest(); other = copy.deepcopy(ev); other.update(id='again'); other['lot']['id']='other'
        r = request([ev,other]); r['cohorts']=[cohort()]
        with patch('baen_economy.materials._die', side_effect=AssertionError('dice before deterministic validation')):
            with self.assertRaisesRegex(MaterialsError, 'duplicate harvest rule'):
                run_materials(r)

    def test_E14_explicit_and_recurring_rejected_by_static_validation(self):
        ev=harvest(); r=request([ev]); r['cohorts']=[cohort()]
        r['recurring']=[dict(id='scheduled',start_period=1,end_period=1,event=copy.deepcopy(ev))]
        r['registry']=[dict(family='fibrous material',status='qualified',source=current(0),
                            qualification='source',sites=['workshop'],owners=['farm'],
                            units=['g'],flows=['RN'],grades=['G2'],releases=['C1'])]
        with self.assertRaisesRegex(MaterialsError,'duplicate harvest rule'):
            validate_materials_inputs(r)

    def test_E10_overdue_option_preserves_commitment(self):
        old=dict(product(),id='old',demand_id='d',status='signed',supplier='old-supplier',remaining_quantity='10',unit_price='4',agreement='signed',source=current(0),due_period=0,payment_terms='on_acceptance')
        req=opening(); req['opening_lots']=[]
        p=plan(r=req,ds=[demand(quantity='10')],cs=controls(operating_floor='0'),old=[old])
        self.assertEqual(p['proposed_orders'],[])
        p=plan(r=req,ds=[demand(quantity='10')],cs=controls(operating_floor='0',assume_overdue_not_arriving=True),old=[old])
        self.assertEqual(p['proposed_orders'][0]['quantity'],'10')
        self.assertEqual(D(p['existing_orders'][0]['outstanding_commitment']),D('40'))

    def test_E10_evidenced_discharge_not_cash_inflow(self):
        old=dict(product(),id='old',demand_id='d',status='signed',supplier='old-supplier',remaining_quantity='10',unit_price='4',agreement='signed',source=current(0),due_period=0,payment_terms='on_acceptance')
        req=opening(); req['opening_lots']=[]
        for status in ('cancelled','defaulted'):
            with self.assertRaises(MaterialsError):
                plan(r=req,old=[dict(old,status=status)])
            closed=dict(old,status=status,closure_authority='signed-cancellation',closure_receipt='supplier-letter',remaining_commitment='7')
            out=plan(r=req,ds=[demand(quantity='10')],cs=controls(operating_floor='0'),old=[closed])
            self.assertEqual(D(out['funding']['existing_commitments']),D('7'))
            self.assertEqual(D(out['funding']['headroom']),D('93'))
            self.assertEqual(out['existing_orders'][0]['status'],status)
            self.assertEqual(out['proposed_orders'][0]['quantity'],'10')

    def test_E10_hold_release_only_non_audit_restricted_cash(self):
        release=event('hold_release',amount='15',release_authority='controller',release_receipt='document')
        r=request([release]); r['cash']['audit_hold']='5'
        result=run_materials(r)['periods'][0]
        self.assertEqual(D(result['state']['cash']['free']),D('115'))
        self.assertEqual(D(result['state']['cash']['restricted']),D('5'))
        self.assertEqual(D(result['state']['cash']['audit_hold']),D('5'))
        self.assertEqual(D(result['financial']['gross']),D('0'))
        self.assertEqual(D(result['financial']['hold_released']),D('15'))
        r['periods'][0]['events'][0]['amount']='16'
        with self.assertRaisesRegex(MaterialsError,'audit'):run_materials(r)
        r['periods'][0]['events'][0]['amount']='2'
        r['periods'][0]['events'].append(dict(release,id='another',amount='1'))
        with self.assertRaisesRegex(MaterialsError,'duplicate hold release receipt'): run_materials(r)

if __name__ == '__main__': unittest.main()
