"""Native subprocess safety and actual zero-gap solver option regressions."""
import importlib.util
import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from baen_economy import production_planner
from baen_economy.materials import MaterialsError
from baen_economy import solver_runtime
from test_solver_review_regressions import production_case,joint_case,industrial_case
from decimal import Decimal as D


@unittest.skipUnless(importlib.util.find_spec("scipy"),"optional pinned solver not installed")
class NativeIsolationTests(unittest.TestCase):
    def tearDown(self):
        solver_runtime._shutdown()

    def simple(self):
        return production_planner.plan_production(*production_case(10,8,10,[(2,1,2,5,3)]))

    def test_real_worker_process_reused_and_cleaned(self):
        first=self.simple()
        worker=solver_runtime._worker
        self.assertIsNotNone(worker)
        self.assertNotEqual(worker.proc.pid,os.getpid())
        self.assertEqual(first,self.simple())
        self.assertIs(worker,solver_runtime._worker)
        solver_runtime._shutdown()
        self.assertIsNotNone(worker.proc.poll())
        self.assertIsNone(solver_runtime._worker)

    def test_native_worker_exit_fails_closed_no_automatic_replay(self):
        solver_runtime._shutdown()
        # Equivalent containment boundary to SIGSEGV, but portable and
        # deterministic: a child dies after accepting an actual solver model.
        command=[sys.executable,"-u","-c","import sys, os; sys.stdin.buffer.readline(); os._exit(91)"]
        with patch.object(solver_runtime,"_worker_command",return_value=command) as spawn:
            with self.assertRaisesRegex(MaterialsError,"worker exited or pipe failed"):
                self.simple()
        self.assertEqual(spawn.call_count,1)
        self.assertIsNone(solver_runtime._worker)
        # An explicitly new synthetic request can start a fresh worker. No
        # solver operation was retried or presented as success.
        self.assertEqual(self.simple()["planned_batches"],{"c0":3})

    def test_native_worker_wall_deadline_terminates_child(self):
        solver_runtime._shutdown()
        command=[sys.executable,"-u","-c","import sys, time; sys.stdin.buffer.readline(); time.sleep(30)"]
        workers=[]
        factory=solver_runtime._Worker
        def start():
            w=factory();workers.append(w);return w
        before=time.monotonic()
        with patch.object(solver_runtime,"_worker_command",return_value=command), \
             patch.object(solver_runtime,"WALL_TIMEOUT_SECONDS",0.1), \
             patch.object(solver_runtime,"_Worker",side_effect=start):
            with self.assertRaisesRegex(MaterialsError,"wall-clock deadline"):
                self.simple()
        self.assertLess(time.monotonic()-before,8)
        self.assertEqual(len(workers),1)
        self.assertIsNotNone(workers[0].proc.poll())
        self.assertIsNone(solver_runtime._worker)

    def test_e12_actual_public_solver_options_are_zero_gap_and_bounded(self):
        scipy,real,Bounds,LinearConstraint,np=production_planner._solver()
        options=[]
        def observe(**kwargs):
            options.append(dict(kwargs["options"]))
            return real(**kwargs)
        model=[(2,1,2,5,3)]
        with patch.object(production_planner,"_solver",
                          return_value=(scipy,observe,Bounds,LinearConstraint,np)):
            production_planner.plan_production(*production_case(10,8,10,model))
            joint_case(10,8,10,model)
            industrial_case(D(10),D(8),D(10),model)
        self.assertGreaterEqual(len(options),5)
        for opts in options:
            self.assertEqual(opts["mip_rel_gap"],0.0)
            self.assertIs(opts["presolve"],False)
            self.assertEqual(opts["time_limit"],60)
        with patch.dict(production_planner.SOLVER_OPTIONS,{"mip_rel_gap":.30}):
            with self.assertRaisesRegex(MaterialsError,"zero-gap"):
                self.simple()

    def test_e12_nonoptimal_incumbent_fails_closed_all_public_planners(self):
        scipy,_,Bounds,LinearConstraint,np=production_planner._solver()
        def partial(**kwargs):
            return SimpleNamespace(success=True,status=1,x=np.zeros(len(kwargs["c"])))
        model=[(2,1,2,5,3)]
        with patch.object(production_planner,"_solver",
                          return_value=(scipy,partial,Bounds,LinearConstraint,np)):
            for call in (lambda:production_planner.plan_production(*production_case(10,8,10,model)),
                         lambda:joint_case(10,8,10,model),
                         lambda:industrial_case(D(10),D(8),D(10),model)):
                with self.assertRaises(MaterialsError):
                    call()


if __name__=="__main__":unittest.main()
