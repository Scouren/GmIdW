---@type schemify.Tool[]
return {
  {
    name = "gmid.point",
    group = "sizing",
    effect = "read",
    fields = {
      { "device", "str", required = true, "The gmid.chars device name." },
      { "by", one_of = { "gm_id", "jd", "gm_w", "width" }, required = true,
        "What `at` fixes: gm/Id (1/V), Id/W (A/m), gm/W (S/m) or W (m; needs id)." },
      { "at", "str_list", required = true, "Its values, e.g. 8, 12, 0.5u." },
      { "l", "str_list", required = true, "Lengths (m, e.g. 150n)." },
      { "id", "str", "Drain current (A): adds W, gm and gds." },
      { "vds", "str", "|VDS| (V); VDD/2 when null." },
    },
    doc = [[
      Operating points of a device, one row per l and at (64 at most): gm_id, jd, gm_w, vgs, vdsat,
      ft, gain (gm*ro), cgg_w, with id also w, gm and gds; SI units, `range` is what the table
      answers. A row outside it has extrapolated true, why and no values: nothing is extrapolated.
      Never type a width: stage the gmid.w(dev, gm_id, l, id) expression. Others (SI, dev a
      string): gmid.vgs/jd/gain/ft(dev, gm_id, l), gmid.gm/gds(dev, gm_id, l, id), gmid.l(dev, l)
      (L clamped into the table), their _at forms with |VDS| last, the Id/W family gmid.vgs_jd,
      gmid.w_jd and the gm/W family gmid.vgs_gmw, gmid.w_gmw (a gm in place of the current).]],
    example = [[
      {"device":"nch","by":"gm_id","at":["8","12","16"],"l":["150n","0.5u"],"id":"10u","vds":null}]],
  },
  {
    name = "gmid.lookup",
    group = "sizing",
    effect = "read",
    fields = {
      { "device", "str", required = true, "The gmid.chars device name." },
      { "gm_id", "num", required = true, "gm/Id (1/V)." },
      { "l", "num", required = true, "Channel length (m)." },
      { "vds", "num", "|VDS| (V); VDD/2 when null." },
    },
    doc = [[
      Deprecated: gmid.point. gm/Id lookup of a device at gm/Id and L (VDS = VDD/2 unless given): VGS, Id/W, intrinsic
      gain, fT. Numbers from the kit's characterized tables, never kit text.]],
    example = [[{"device":"nch","gm_id":12,"l":5e-7,"vds":null}]],
  },
  {
    name = "idw.lookup",
    group = "sizing",
    effect = "read",
    fields = {
      { "device", "str", required = true, "The gmid.chars device name." },
      { "jd", "num", required = true, "Id/W (A/m)." },
      { "l", "num", required = true, "Channel length (m)." },
      { "vds", "num", "|VDS| (V); VDD/2 when null." },
    },
    doc = [[
      Deprecated: gmid.point. Id/W lookup of a device at current density and L (VDS = VDD/2 unless given): VGS, gm/Id,
      intrinsic gain, fT. Numbers from the kit's characterized tables, never kit text.]],
    example = [[{"device":"nch","jd":2.5,"l":5e-7,"vds":null}]],
  },
  {
    name = "gmw.lookup",
    group = "sizing",
    effect = "read",
    fields = {
      { "device", "str", required = true, "The gmid.chars device name." },
      { "gm_w", "num", required = true, "gm/W (S/m)." },
      { "l", "num", required = true, "Channel length (m)." },
      { "vds", "num", "|VDS| (V); VDD/2 when null." },
    },
    doc = [[
      Deprecated: gmid.point. gm/W lookup of a device at transconductance density and L (VDS = VDD/2 unless given): VGS,
      gm/Id, Id/W, intrinsic gain, fT. Answers on the rising side of the row's gm/W peak.]],
    example = [[{"device":"nch","gm_w":40,"l":5e-7,"vds":null}]],
  },
  {
    name = "gmid.size",
    group = "sizing",
    effect = "read",
    fields = {
      { "device", "str", required = true, "The gmid.chars device name." },
      { "gm_id", "num", required = true, "gm/Id (1/V)." },
      { "l", "num", required = true, "Channel length (m)." },
      { "id", "num", required = true, "Drain current (A)." },
      { "vds", "num", "|VDS| (V); VDD/2 when null." },
    },
    doc = [[
      Deprecated: gmid.point with id. W = Id/(Id/W) at gm/Id and L, with gm and gds.]],
    example = [[{"device":"nch","gm_id":12,"l":5e-7,"id":1e-5,"vds":null}]],
  },
  {
    name = "gmid.characterize",
    group = "sizing",
    effect = "spawn",
    admit = "run",
    long = true,
    doc = [[
      Characterize the project's gmid.chars devices on the simulator (a task); the tables reload
      when it is done. A record: `device nmos` with `pdk <SPRack kit>`, `cell <kit device>` and
      optional `corner`, `temp` (C), `sim` (ngspice default, xyce, vacask), `l` (um list), `lut`
      (default .schemify/gmid/<device>.glut). A record without pdk and cell names an existing
      table and is skipped. Xyce reports no Cgg and is refused; a VACASK gm or gds that disagrees
      with the table's Id slope is refused. Never write a gm/Id testbench by hand.]],
    example = [[{}]],
  },
}
