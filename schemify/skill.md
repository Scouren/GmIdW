gm/Id sizing from the project's characterized tables (`gmid.chars`; `doc.read gmid.chars` lists
the devices, usually `nmos` and `pmos`). A kit's cell name is never a device name.

Look up one bias point by the quantity you fix (SI units, optional `vds` is |VDS|):
- `gmid.lookup` fixes gm/Id (1/V): VGS, Id/W, gain, fT.
- `idw.lookup` fixes Id/W (A/m): VGS, gm/Id, gain, fT.
- `gmw.lookup` fixes gm/W (S/m): VGS, gm/Id, Id/W, gain, fT.

`gmid.size` gives W, gm and gds for a current. Stage the width as `gmid.w(dev, gm_id, l, id)` with
the same arguments, never the number, so a kit switch re-solves it. Write every L as
`gmid.l("nmos", 150n)`: a fixed-gate kit (ASAP7) clamps it to its one length.

Errors (X010) name the characterized devices. For a listed device they mean the bias is outside
the table: L out of range (use `gmid.l`), a gm/Id, Id/W or gm/W the device cannot reach at that L,
or Id <= 0. Move the bias; never extrapolate.
No table yet: stage a `gmid.chars` record, then run `gmid.characterize`.
