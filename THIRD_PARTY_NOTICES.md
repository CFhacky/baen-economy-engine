# Third-Party Notices

## Brunnfeld Agentic World

Source: <https://github.com/marcopatzelt/brunnfeld-agentic-world>

Pinned commit: `e0656ca01630333e26c622ffd4ba4c973b79eebe`

Adapted material: the available-to-promise calculation in `src/inventory.ts`,
`getInventoryQty`, and the associated `InventoryItem.reserved` concept.

MIT License

Copyright (c) 2025 Marco Patzelt

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
## SciPy / HiGHS (optional production optimizer)

Source: <https://github.com/scipy/scipy>, version `1.17.0` (BSD-3-Clause).
The optional runtime invokes upstream `scipy.optimize.milp`, which uses HiGHS
(<https://github.com/ERGO-Code/HiGHS>, MIT). No upstream solver source is copied
or reimplemented. The optional installed wheels carry their own licenses.
Optimizer input and output are independently audited by Baen's exact material
engine. Solver optimality is numerical, not a formal global proof.

## Beancount (optional external journal checker)

Source: <https://github.com/beancount/beancount>, version 3.2.3, GPL-2.0-only.
An independently installed checker is invoked as a separate process; no
Beancount code is copied into this repository or linked into the Baen runtime.
An ephemeral exact-cent synthetic ledger is passed to its CLI, and never posted.
