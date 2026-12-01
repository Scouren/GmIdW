gm/Id sizing from the project's characterized tables (`gmid.chars`; `doc.read gmid.chars` lists
the devices, usually `nmos` and `pmos`). A kit's cell name is never a device name.

`gmid.point {device, by, at, l, id, vds}` answers every sizing question in one call: up to 64 rows
over the targets `at` (by gm_id 1/V, jd A/m, gm_w S/m or width m) and the lengths `l`, each with
gm_id, jd, vgs, vdsat, ft, gain (gm*ro) and cgg_w; with `id` also w, gm, gds. Compare lengths and
inversion levels in one call. A row with `extrapolated` true has no values: `range` says what the
table answers; move the bias, never extrapolate. `vds` is |VDS|.

Stage the width as `gmid.w(dev, gm_id, l, id)` with the same arguments, never the number, so a kit
switch re-solves it. Write every L as `gmid.l("nmos", 150n)`: a fixed-gate kit (ASAP7) clamps it.

Errors (X010) name the characterized devices. No table yet: stage a `gmid.chars` record, then run
`gmid.characterize`.
