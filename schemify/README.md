# gm/Id sizing

Sizes transistors from tables your own simulator made. You choose how hard each device works (its
gm/Id) and its length; the width follows from the current, and follows again when the kit, the
corner or the current changes.

| Use it for | Where |
|---|---|
| A width that re-solves itself: `gmid.w("nmos", 15, 500n, 10u)` | any parameter, as a formula |
| gm, gds, gain, fT and VGS of a device at a bias | formulas, and the numbers in a cell's docs page |
| Comparing lengths and inversion levels before you size | ask the agent |

**First:** ask the agent to characterize the project's devices. It lists them in `gmid.chars` and sweeps
each one once, on ngspice or VACASK. Outside a table there is no answer: nothing is extrapolated.

It needs a PDK in the project and a simulator from the Simulators tab. The library is
[GmIdW](https://github.com/Scouren/GmIdW), which also works in plain Python.
