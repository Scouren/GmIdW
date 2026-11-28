# GmIdW: gm/Id sizing for Schemify

GmIdW is a plugin for the [Schemify](https://github.com/Scouren/Schemify-Releases) schematic
editor that sizes MOSFETs by the gm/Id method. You characterize each device once, with ngspice
or ESPice, into a lookup table (LUT) stored in the project. After that, expressions on a cell's
docs page call `gmid.w`, `gmid.gm`, `gmid.ft` and the rest to turn an inversion-level target
(gm/Id) or a current density (Id/W) and a length into a width, transconductance, gain or transit
frequency. A design is then sized from targets instead of guessed widths, and Schemify
recomputes every value when a table changes. The repository root is the plugin (Rust, compiled
to WebAssembly); the C++ library and `gmid_runner` CLI it grew out of live in
[`cpp/`](#c-library-and-cli-cpp).

For example, the width of an nfet at gm/Id = 15 1/V, L = 0.5 µm and Id = 10 µA is one var on the
docs page, which evaluates to 3.881 µm on the committed sky130 sample table:

```
var W_in "gmid.w(\"nfet_01v8\", 15, 0.5u, 10u)"
  unit m
```

## Install

GmIdW ships inside Schemify as a built-in package, at the commit Schemify pins, so there is
nothing to download. It is off until you turn it on.

**From the store.** Open the store, find **gmid** under *Installed* (tagged *Built-in*), and
press *Enable*. Schemify asks you to allow the grants listed below.

**From your config**, for every project, in `~/.config/schemify/init.lua`:

```lua
schemify.pack.add {
  { builtin = "gmid", grant = { "read_project", "write_project", "spawn:ngspice", "spawn:espice" } },
}
```

**For one project**, name a Lua file in the project's `schemify.project` header and add the
plugin there. Schemify asks you to trust the file the first time the project opens:

```
schemify 1 project
  init project.lua
```

```lua
-- project.lua
schemify.pack.add {
  { src = "https://github.com/Scouren/GmIdW", grant = { "read_project", "write_project", "spawn:ngspice" } },
}
```

A `src` naming this repository without `rev` or `version` resolves to the built-in copy. Add
`rev = "<commit>"` to run a specific commit of this repository instead; Schemify then clones it
and installs the committed, prebuilt `gmid_lut.wasm`. No version has been tagged yet.

**From source**, point a spec at a checkout: `{ path = "~/src/GmIdW", name = "gmid", grant = { … } }`
(build it first, see [Building and testing](#building-and-testing)).

The plugin gets the grants that both its `schemify.project` requests and you allow.
`read_project` loads `gmid.chars` and the tables and is enough to use existing ones.
`write_project` and `spawn:ngspice` or `spawn:espice` (the simulator a device's `sim` names) are
needed only to characterize devices.

## Usage

1. List your devices in `gmid.chars` at the project root (see [`gmid.chars`](#gmidchars)), either
   with a ready-made table (`lut`) or with a SPICE deck to characterize (`deck`).
2. To build tables, run **Tools → gm/Id: characterize devices** (`gmid.characterize`). The plugin
   simulates every device that has a deck and writes `.schemify/gmid/<device>.glut`. After
   editing `gmid.chars`, run **Tools → gm/Id: reload lookup tables** (`gmid.reload`).
3. Call the [functions](#functions) from `var` expressions on a cell's docs page, and use the vars
   in instance parameters. The [OTA example](#example-a-5-transistor-ota-input-pair-sized-both-ways)
   sizes an input pair both ways.

Simulator errors go to Schemify's log; the table already loaded stays in use.

## Functions

Three families on the same tables, one per sizing flow. All arguments and results are SI. `dev`
is a device name from `gmid.chars` (a string), `gm_id` is gm/Id in 1/V, `jd` the current
density |Id|/W in A/m (1 A/m = 1 µA/µm), `gm_w` the transconductance density gm/W in S/m
(1 S/m = 1 µS/µm), `l` the channel length in metres, `id` the drain current in amperes, `gm`
the transconductance in siemens, `vds` the drain-source voltage magnitude in volts.

| gm/Id-driven: pick gm/Id | Id/W-driven: pick Id/W | gm/W-driven: pick gm/W | Arity | Result |
|---|---|---|---|---|
| `gmid.vgs(dev, gm_id, l)` | `gmid.vgs_jd(dev, jd, l)` | `gmid.vgs_gmw(dev, gm_w, l)` | 3 | \|VGS\| (V) |
| `gmid.jd(dev, gm_id, l)` | `gmid.gm_id_jd(dev, jd, l)` | `gmid.gm_id_gmw(dev, gm_w, l)`, `gmid.jd_gmw(dev, gm_w, l)` | 3 | the other key(s): Id/W (A/m), gm/Id (1/V) |
| `gmid.w(dev, gm_id, l, id)` | `gmid.w_jd(dev, jd, l, id)` | `gmid.w_gmw(dev, gm_w, l, gm)` | 4 | width W = id / jd, resp. gm / gm_w (m) |
| `gmid.gm(dev, gm_id, l, id)` | `gmid.gm_jd(dev, jd, l, id)` | `gmid.id_gmw(dev, gm_w, l, gm)` | 4 | gm = gm/Id · id (S), resp. Id = gm / (gm/Id) (A) |
| `gmid.gds(dev, gm_id, l, id)` | `gmid.gds_jd(dev, jd, l, id)` | `gmid.gds_gmw(dev, gm_w, l, gm)` | 4 | gds = gm / gain (S) |
| `gmid.gain(dev, gm_id, l)` | `gmid.gain_jd(dev, jd, l)` | `gmid.gain_gmw(dev, gm_w, l)` | 3 | intrinsic gain gm/gds (V/V) |
| `gmid.ft(dev, gm_id, l)` | `gmid.ft_jd(dev, jd, l)` | `gmid.ft_gmw(dev, gm_w, l)` | 3 | transit frequency gm / (2π·Cgg) (Hz) |
| `gmid.<f>_at(…, vds)` | `gmid.<f>_jd_at(…, vds)` | `gmid.<f>_gmw_at(…, vds)` | +1 | each of the above at \|VDS\| = `vds` instead of the nominal VDS |
| `gmid.l(dev, l)` | | | 2 | `l` clamped into the device table's L range (m): the nearest length the PDK offers, e.g. ASAP7's one fixed 21 nm gate |

The `_at` variants (`gmid.vgs_at(dev, gm_id, l, vds)`, …, `gmid.w_jd_at(dev, jd, l, id, vds)`,
`gmid.w_gmw_at(dev, gm_w, l, gm, vds)`)
take `vds` as their last argument; at the nominal VDS they return exactly what the plain
function returns. `vds` must lie on the table's VDS axis (0.15 V … VDD for a default
characterization).

Registry records (`contribute functions`, [plugin ABI](https://github.com/Scouren/Schemify-Plugins/blob/main/docs/spec/plugin-abi.md) §7): `function <name> <fn_id> <arity>` with
`fn_id = index + 64 × generation`, index in the table order: vgs 0 … ft 6, vgs_at 7 … ft_at 13,
l 14, then the Id/W family in the same row order, vgs_jd 15 … ft_jd 21, vgs_jd_at 22 …
ft_jd_at 28, then the gm/W family in its own order (vgs, gm_id, jd, w, id, gds, gain, ft),
vgs_gmw 29 … ft_gmw 36, vgs_gmw_at 37 … ft_gmw_at 44. The generation starts at 0 on `Load` and advances whenever the loaded tables
change (a LUT loads or a characterization finishes); the plugin then re-declares the set, so the
host's registry epoch moves and it re-evaluates every expression that calls `gmid.*` (an
identical re-declaration would be ignored). `schemify_call` reads `fn_id % 64` (16 before the
Id/W family, 32 before the gm/W family; fn_ids are never stored, docs pages call by name).

Errors: every failure is `E_RANGE` (the host reports `X010`): unknown device or no table loaded
for it, wrong arity or argument type, `l` outside the table's L axis (no extrapolation; a 1e-9
relative slack absorbs `0.5u` vs `0.5e-6` rounding), `vds` outside the VDS axis (1 nV slack),
`gm_id`, `jd` or `gm_w` not reachable (below), `id ≤ 0` or `gm ≤ 0`, or a non-finite result. The functions never
panic, and an answer is only ever a number: no text from the tables, the deck or the kit.

### Two flows, one table

In every flow W is never chosen: it is the drain current over the current density the bias
point has (or gm over the transconductance density). Only the key differs:

- **gm/Id-driven** (Jespers & Murmann's default): the specs fix gm/Id and L; the table gives
  Id/W, so `W = id / gmid.jd(dev, gm_id, l)`, which is `gmid.w(dev, gm_id, l, id)`.
- **Id/W-driven** (current-density sizing, e.g. ECE 636's: 0.1 A/m deep weak, 10 A/m deep
  strong inversion): the designer fixes Id/W and L; `W = id / jd` directly, which is
  `gmid.w_jd(dev, jd, l, id)`, and the table gives gm/Id, VGS, gain and ft at that density.
  This is the flow that still works in weak inversion, where gm/Id flattens towards
  1/(n·UT) and stops placing the device.
- **gm/W-driven**: the spec fixes gm (a GBW, a noise floor) and the designer fixes the
  transconductance density gm/W and L; `W = gm / gm_w` directly, which is
  `gmid.w_gmw(dev, gm_w, l, gm)`, the current it costs is `gmid.id_gmw(dev, gm_w, l, gm)`, and
  the table gives gm/Id, Id/W, VGS, gain and ft at that density.

Names: the Id/W family is the gm/Id family's names with `_jd` (the key) before the `_at` (the
VDS argument), arguments in the same order with `jd` in `gm_id`'s place, so a page switches
flow by renaming the call; the one exception is the key itself, `gmid.jd` ↔ `gmid.gm_id_jd`,
which are each other's inverse. The gm/W family has its own rows (`_gmw` before `_at`): it
answers both other keys (`gmid.gm_id_gmw`, `gmid.jd_gmw`) and is sized by `gm` rather than `id`
(`gmid.w_gmw`, `gmid.id_gmw`, `gmid.gds_gmw`). They stay under `gmid.`, the plugin's own namespace: a separate
`idw.` would be one more namespace for composition (last wins) to collide on.

`Vdsat` is not stored (no simulator reports it uniformly); `2 / gmid.gm_id_jd(dev, jd, l)` is
the V* = 2·Id/gm the gm/Id literature uses in its place. The inversion coefficient
IC = Id / (I_spec·W/L) is not offered: I_spec needs n and µCox, which the tables do not hold,
and estimating them from the table is a model fit, not a lookup.

### Query semantics

Every function evaluates one operating point at (gm_id, l), (jd, l) or (gm_w, l), at `vds` for the `_at`
variants and at the device's nominal VDS (VDD/2 by default, stored in the LUT) for the others:

1. the two VDS rows bracketing that VDS are blended linearly;
2. VGS is found by inverse lookup of the key along VGS, scanning down from the highest VGS:
   - gm/Id rises from strong towards weak inversion; the scan stops at the first VGS where gm/Id
     reaches `gm_id`. A dip on the way (a local maximum in moderate inversion, which sky130 pfet
     bins show) is crossed; cutoff (no current) ends the row. Reachable targets therefore form
     `[gm/Id at VDD, the row's highest gm/Id]` per L row, and VGS still falls as `gm_id` rises;
   - Id/W falls monotonically with VGS, so every `jd` has one answer, inside a gm/Id dip too;
     the usable branch ends at cutoff or where the current stops falling (terminal leakage
     rising again in deep subthreshold, which an ESPice LUT can show). Reachable targets form
     `[Id/W at the branch's end, Id/W at VDD]`: on the sky130 nfet at L 0.5 µm,
     1.1e-7 … 211 A/m;
   - gm/W rises with VGS and can flatten or fall at high VGS (mobility degradation, velocity
     saturation; the sky130 nfet peaks at 1.65 … 1.775 V on six of its eight rows), so one
     gm/W can sit on both sides of the peak. The answer is always the low-VGS one: the branch
     runs down from the peak (the lowest VGS with the row's highest gm/W) while gm/W keeps
     falling, and ends at cutoff or where leakage makes it rise again. Past the peak the same
     gm/W costs more current at a lower gm/Id, which no design wants. Reachable targets form
     `[gm/W at the branch's end, the row's peak]`. A gm/Id point past the peak (gm/Id close to
     its value at VDD) therefore comes back from the gm/W lookup as its lower-VGS twin, with a
     higher gm/Id;
3. inside the bracketing VGS cell, VGS and gm/Id are interpolated linearly and id, gm, gds and
   Cgg geometrically (exact for the exponential weak-inversion current). Every key solves for the
   fraction on this one curve (gm/Id linearly, Id/W and gm/W in log), so on a grid length each
   lookup is the exact inverse of the others (gm/W's on its branch);
4. the two L rows bracketing `l` are blended in log L, quantities and gm/Id geometrically
   (exact for the power laws jd ∝ 1/L, ft ∝ 1/L²), VGS linearly; a length on the grid uses
   that row alone. An Id/W or gm/W key is carried to each row as `key·l/l_row` first (at fixed
   gm/Id, jd ∝ 1/L and so gm/W = gm/Id · jd ∝ 1/L), so on a device that obeys that power law
   both rows give the same gm/Id.

Against a synthetic EKV device (closed-form gm, gds, Cgg; `src/synth.rs`) sampled on the
characterization grid, every gm/Id-keyed function agrees with the exact answer within 2 % (worst
measured 1.5 %, at off-grid L), VGS within 2 mV, at the nominal VDS and off it (id and gm are
linear in VDS in that model, so the VDS blend adds no error beyond f32 storage). The Id/W-keyed
functions, from VGS 0.15 V (Id/W ≈ 8e-6 A/m at L 8 µm) to 1.45 V, agree within 0.12 %.

Consistency of the two flows (gm/Id → `gmid.jd` → `gmid.gm_id_jd`, and every other quantity of
the twin function, `tests` in `src/lib.rs`):

| | on a grid length | between grid lengths |
|---|---|---|
| EKV oracle, VDS 0.3 … 1.35 V | 4e-16 | 3.2e-5 |
| sky130 nfet, every row, gm/Id across its range | 1e-16 | 2.6 % in gm/Id, 1.6 mV in VGS (near the weak-inversion peak, where gm/Id hardly moves with Id/W) |
| sky130 pfet | 1e-16 | 6 % in gm/Id, 6.4 mV in VGS (across the short-L dip) |

gm/Id → the point's gm/W → `gmid.gm_id_gmw`, and every other quantity of the twin (W and Id
sized by gm = gm/Id · id): 5.4e-16 on the grid and 1.1e-4 between grid lengths on the EKV
oracle; 3.9e-16 on every sky130 grid row, for points on the rising side of the gm/W peak (the
8 of 336 sampled points past it come back as their lower-VGS twin, by the branch rule).
`gmid.w_gmw` is `gm / gm_w` exactly. The gm/W of a point is the interpolated gm/W table, which
equals gm/Id · Id/W at grid VGS and within interpolation error between them.

`gmid.w_jd(dev, gmid.jd(dev, g, l), l, id)` equals `gmid.w(dev, g, l, id)` bit for bit
everywhere. Between grid lengths the two flows blend two different row points, so they agree to
the interpolation error rather than exactly; a design that needs them bit-identical picks L on
the grid (the lengths in `gmid.chars`).

### Example: a 5-transistor OTA input pair, sized both ways

20 µA tail, so 10 µA per input device; L = 0.5 µm; sky130 nfet (the committed sample table).
On the cell's [docs page](https://github.com/Scouren/Schemify-Plugins/blob/main/docs/spec/docs-page.md), side by side:

```
# gm/Id-driven                                      # Id/W-driven
var id_in 10u                                       var id_in 10u
var L_in 0.5u                                       var L_in 0.5u
var gm_id_in 15                                     var jd_in 2.576
  unit 1/V                                            unit A/m
var jd_in "gmid.jd(\"nfet_01v8\", gm_id_in, L_in)"    var gm_id_in "gmid.gm_id_jd(\"nfet_01v8\", jd_in, L_in)"
  unit A/m                                            unit 1/V
var W_in "gmid.w(\"nfet_01v8\", gm_id_in, L_in, id_in)" var W_in "gmid.w_jd(\"nfet_01v8\", jd_in, L_in, id_in)"
  unit m                                              unit m
var gm_in "gmid.gm(\"nfet_01v8\", gm_id_in, L_in, id_in)" var gm_in "gmid.gm_jd(\"nfet_01v8\", jd_in, L_in, id_in)"
  unit S                                              unit S
var A_in "gmid.gain(\"nfet_01v8\", gm_id_in, L_in)"  var A_in "gmid.gain_jd(\"nfet_01v8\", jd_in, L_in)"
var ft_in "gmid.ft(\"nfet_01v8\", gm_id_in, L_in)"   var ft_in "gmid.ft_jd(\"nfet_01v8\", jd_in, L_in)"
  unit Hz                                             unit Hz
```

| | gm/Id-driven | Id/W-driven |
|---|---|---|
| picked | gm/Id = 15 1/V | Id/W = 2.576 A/m |
| read | Id/W = 2.5764 A/m | gm/Id = 15.0006 1/V |
| W | 3.8814 µm | 3.8820 µm |
| gm | 150.00 µS | 150.01 µS |
| gm/gds | 112.21 | 112.21 |
| ft | 2.4146 GHz | 2.4143 GHz |

The 0.02 % in W is the four digits typed for `jd_in`; with `jd_in` set to the gm/Id flow's
`gmid.jd(…)` value (2.5763959056726686) the Id/W flow gives gm/Id = 15 and W = 3.8813910462992726
µm, the same bits.

## `gmid.chars`

Project-root config in Schemify's line-record syntax ([format spec](https://github.com/Scouren/Schemify-Plugins/blob/main/docs/spec/format.md) §2; no `schemify` header). One
`device <name>` record per device; `<name>` is a word and is what `dev` matches.

| Attribute | Meaning |
|---|---|
| `lut <path>` | project-relative LUT file; default `.schemify/gmid/<name>.glut` |
| `deck <path>` | project-relative SPICE file with the model includes and options; its presence makes the device characterizable |
| `inst "<template>"` | instance line; `{n}` instance number, `{l}` / `{w}` in µm; nodes `d g s b` |
| `op "<template>"` | OP-parameter vector prefix; `{n}` instance number; the ngspice sweep saves `<prefix>[<id>]`, `[gm]`, `[gds]`, `[cgg]` (required for ngspice, ignored by espice) |
| `id <name>` | OP name of the drain current, default `id` (BSIM4); `ids` for BSIM-CMG through OSDI (ASAP7); ignored by espice |
| `sim ngspice\|espice` | the simulator, default `ngspice` (see "The sweep"); espice needs `inst` to name the nodes `d g s b` first after the instance name, in that order, and at most 8 lengths |
| `polarity n\|p` | default `n`; `p` sweeps negative VGS/VDS and stores magnitudes |
| `vdd <V>` | supply (required with `deck`) |
| `l <µm>…` | lengths to simulate (required with `deck`; sorted, ≤ 64) |
| `w <µm>` | width simulated at, default 1; results are per metre |
| `note <text>` | provenance text stored in the LUT |

`inst`, `op`, `id`, `sim`, `vdd` and `l` without `deck` are an error, as are unknown attributes, duplicate
devices and paths that leave the project. A device with only `lut` loads an existing table
(load path b). Example (the app's OTA fixture):

```
device nfet_01v8
  lut gmid/nfet_01v8.glut

device pfet_01v8
  lut gmid/pfet_01v8.glut
```

and a characterizable sky130 device (the deck holds `.option scale=1.0u`, `.param
mc_mm_switch=0 mc_pr_switch=0` and the `.include`s of `lod.spice`, `corners/tt/nonfet.spice` and
the device's `__tt.corner.spice` / `__mismatch.corner.spice`):

```
device nfet_01v8
  deck models/sky130_nfet_tt.spice
  inst "X{n} d g s b sky130_fd_pr__nfet_01v8 W={w} L={l} nf=1"
  op "@m.x{n}.msky130_fd_pr__nfet_01v8"
  vdd 1.8
  l 0.15 0.18 0.25 0.5 1 2 4 8
  note "sky130_fd_pr tt, 27 C"
```

## Event flow

- `Load`: contribute `functions` (generation 0), `commands` (`gmid.characterize`,
  `gmid.reload`) and two `ui` items under `menu.tools`; read `gmid.chars`, then each device's
  LUT. A missing config or LUT only logs (info).
- `gmid.reload`: re-read `gmid.chars` and every LUT (run it after editing the config).
- `gmid.characterize [device]` (all characterizable devices without an argument): write
  `.schemify/gmid/work/<dev>.sp` → spawn the simulator (cwd = the project root): ngspice
  `ngspice -b .schemify/gmid/work/<dev>.sp`, then read every `.schemify/gmid/work/<dev>.<n>.data`
  (one per length, all requested at once, each parsed in its own `IoDone` event); ESPice
  `espice -b --tokenizer=ngspice -r .schemify/gmid/work/<dev>.raw .schemify/gmid/work/<dev>.sp`,
  then read that one binary raw file (parsed in one event) → when the last block arrives, build
  the LUT, load it, re-declare the functions → write the `lut` path. Each step starts on the previous
  step's `IoDone`, so the plugin does not rely on the host running requests in issue order;
  ≤ 256 requests pending. A failed write, a non-zero simulator exit, a missing or malformed data
  or raw file only log an error; the loaded table is kept. A failed simulator's output goes to
  `.schemify/gmid/work/<dev>.log` and the log names that file: simulator output can quote the
  PDK's model files, which may be proprietary, so no kit text reaches the log (nor a docs page:
  the functions answer only numbers).

`ponytail:` characterization uses the `spawn` capability, not core `run` requests, because the
ABI does not allow it yet: a plugin `run` record names a bench that is already a project cell
(a `.shbench` the plugin writes is indexed only on the next project load), and `RunDone` /
the `Results` snapshot carry the job's scalar outputs, not its raw file or directory, while the
LUT needs the whole (L, VDS, VGS) grid of four OP quantities. Switch to a generated `.shbench`
+ `run` once the ABI can run a written bench and hand back the job directory.

### The sweep

The simulator is chosen per device by `sim` in `gmid.chars`, not by the user config's
`schemify.opt.simulator`: a plugin cannot read the user config (the ABI gives it the project and
the host's tables, not `init.lua`), and a LUT is a project artefact whose provenance should not
change with who regenerates it. `spawn` resolves the program on `PATH` with the app's
environment, so ESPice's Verilog-A compiles (ASAP7) need `ZIG` set where the app starts.

**ngspice.** One netlist per device: every L is a parallel instance on shared nodes (`Vgs g`, `Vds d`,
`Vs s`, `Vb b`, all from ground), one nested DC sweep `dc Vgs 0 VDD VDD/72 Vds VDD/12 VDD
VDD/12` (negated for p), and per instance one `wrdata` file (`wr_singlescale` + `wr_vecnames`) of
its four OP vectors. gm, gds and Cgg come from the model's OP parameters (no numeric derivatives,
unlike the salvage). The builder takes the VGS axis from the first scale run, checks every block
repeats it, and derives the VDS axis from the planned step.

Fuel: each 73 × 12 file is ~55 KB; the worst event (the last file, which also builds and encodes
the LUT) measured ≈ 15 M fuel against 10^8 per event (`tests/guest.rs`, which drives the built
module with wasmi). A single file for all 8 lengths measured ≈ 150 M and did not fit — hence
one file per length.

**ESPice** (ESPice has no device OP vectors and ignores `.control`, so the sweep reads terminal currents).
One netlist per device:

```
* gmid-lut espice sweep
* gm/Id characterization of <dev> (generated by the gmid-lut plugin)
.option search="../../.."            ESPice resolves paths from the including file's directory,
.include "<deck>"                    never the cwd: this reaches the project root from the work dir
.param vgs=0 vds=0
Vda<n> da da<n> 0                    per length n: copy a, drain and gate behind 0 V ammeters
Vga<n> ga ga<n> 0
<inst, {n} → a<n>, nodes da<n> ga<n> s b>
Vdb<n> db db<n> 0                    copy b, drain ammeter, gate on the shared node
<inst, {n} → b<n>, nodes db<n> gb s b>
Vgsa ga 0 dc {vgs} ac 1              AC on copy a's gate
Vdsa da 0 dc {vds}
Vgsb gb 0 dc {vgs}
Vdsb db 0 dc {vds} ac 1              AC on copy b's drain
Vs s 0 0
Vb b 0 0
.save i(vda1) i(vga1) i(vdb1) …
.op
.ac lin 1 1e6 1e6
.step param vds list <VDD/12 … VDD>  outer
.step param vgs list <0 … VDD>       inner: ESPice varies the last .step fastest
```

(VGS, VDS negated for p.) ESPice writes one binary raw file with an `.op` and an `.ac` plot per
point, named `… (vds=…, vgs=…)`; the parser checks every point against the planned grid and
order, reads the variable indices from the first pair and requires every later plot's header to
match it, and takes **Id = i(vda)** at the OP, **gm = Re i(vda)**, **gds = Re i(vdb)** and
**Cgg = Im i(vga) / 2πf** (f = 1 MHz). These are terminal quantities, so they differ from
ngspice's OP vectors by definition, and the LUT's provenance says so ("espice characterization
(… terminal id and gds; cgg includes overlap …)"):

- id and gds include junction leakage and GIDL (`@m[id]` is the channel current), visible in deep
  subthreshold and in the linear region of long devices;
- Cgg includes the overlap capacitances (`@m[cgg]` is intrinsic), so ft from an ESPice LUT is
  lower.

Measured on FreePDK45 (`tests/espice.rs`, ESPice 1.0.0 vs ngspice 44.2, L 0.05/0.2/1 µm, VDD
0.8 V, points with Id > 1 µA/µm), relative differences, median (worst):

| | id | gm | gds | Cgg ESPice / ngspice |
|---|---|---|---|---|
| NMOS_VTL | 8.9e-6 (1.4e-3) | 9.8e-6 (5.1e-3) | 1.6e-5 (5.8e-3) | 1.31 (1.04 … 8.5) |
| PMOS_VTL | 2.2e-5 (5.6e-3) | 2.5e-5 (1.8e-2) | 2.6e-5 (9.5e-3) | 1.28 (1.04 … 8.5) |

The worst id points are definitional: at L = 1 µm, VGS 0.7 V, VDS 0.067 V ngspice's own terminal
current i(vd) = 1.062016e-5 A matches ESPice's 1.062021e-5 A while `@m[id]` = 1.063035e-5 A.
ngspice takes 0.05 s for that grid, ESPice ≈ 3 s (876 operating points, each with its own AC).

Fuel: the raw file is ≈ 1.7 MB at 8 lengths; parsing and building measured ≈ 73 M fuel of the
10^8 per event (`tests/guest.rs`), hence at most 8 lengths with espice. `ponytail:` one deck
for all lengths; split it into decks of ≤ 8 lengths run in sequence when a device needs more.

**ASAP7 on ESPice.** ESPice has no built-in BSIM-CMG and refuses OSDI (`pre_osdi` is fatal),
so the deck loads the kit's Verilog-A source itself, and the instance connects the module's
5th (thermal) port, grounded (the cards set `shmod = 0`), with `mfactor=` rather than `m=` if a
multiplier is written:

```
# gmid/asap7_tt_espice.sp
.hdl ".schemify/pdks/asap7/<h>/va/code/bsimcmg/vacode/bsimcmg.va"
.lib ".schemify/pdks/asap7/<h>/models/corners.lib" tt

# gmid.chars
device nmos_asap7
  deck gmid/asap7_tt_espice.sp
  inst "N{n} d g s b 0 nmos_rvt nfin=14 l={l}u"
  sim espice
  vdd 0.8
  l 0.021
  w 0.987
```

The first run compiles BSIM-CMG (≈ 4 min, 2.8 GB; ESPice caches it); measured: Id =
6.284561e-5 A at VGS = VDS = 0.4 V, the ngspice + OpenVAF value (`tests/espice.rs`).

`ponytail:` the grid is fixed (25 mV × 150 mV at 1.8 V); add `vgs_step`/`vds_step` attributes
when someone needs a finer one.

## `.glut` v2 format

Little-endian, no padding:

| Field | Type |
|---|---|
| magic `GLUT` | 4 bytes |
| version = 2 | u32 |
| polarity (0 n, 1 p) | u8 |
| vdd (V), nominal VDS (V) | f64, f64 |
| device name | u16 length + UTF-8 (≤ 256) |
| provenance | u16 length + UTF-8 (≤ 4096) |
| nL, nVDS, nVGS | u16 × 3 (each ≤ 4096, product ≤ 2^22) |
| L (m), VDS (V), VGS (V) axes | f64 × (nL + nVDS + nVGS), strictly ascending |
| id/W (A/m), gm/W (S/m), gds/W (S/m), Cgg/W (F/m) | f32 × cells each, cell `((l·nVDS)+d)·nVGS+g` |

The decoder checks every declared size against the caps and the bytes present before
allocating, rejects trailing bytes, non-finite values, unsorted axes and a nominal VDS outside
the VDS axis, and never panics (tested on every truncation of a valid file and on random bit
flips).

Why binary rather than line records: a LUT is ~30 k numbers per quantity block. As text it would
be ~3.5× larger (≈ 400 KB per device instead of 113 KB) and every load would run a float parser over
it inside the interpreter's fuel budget; the binary form is a bounds-checked copy. LUTs are
derived artefacts (regenerated from the PDK, default location under the git-ignored
`.schemify/`), so they do not need line-record diffs; the human-edited part, `gmid.chars`, is
line records.

## Samples

`tests/fixtures/schemify/ota/gmid/{nfet,pfet}_01v8.glut` (copies of Schemify's OTA fixture
project's tables) are real ngspice-44.2 runs of sky130
`sky130_fd_pr__nfet_01v8` / `__pfet_01v8` (tt, 27 °C, VDD 1.8 V, W = 1 µm, L = 0.15, 0.18, 0.25,
0.5, 1, 2, 4, 8 µm — the W = 1 model bins), made by

```
cargo run --example characterize -- <sky130_fd_pr models root> tests/fixtures/schemify/ota/gmid
```

which runs the plugin's own config parser, netlist generator, `wrdata` parser and LUT builder
with `std::process` in place of the host's `spawn`. Reachable gm/Id: nfet from ≈ 1.2 up to
26–32 V⁻¹ at every L; pfet from ≈ 1.2–2.3 up to ≈ 29–31 V⁻¹ for L 0.25–8 µm, 27 V⁻¹ at L 0.18 µm
and 23 V⁻¹ at L 0.15 µm (still rising at VGS = 0). The pfet bins at L 0.15, 0.18 and 8 µm show a
local gm/Id maximum in moderate inversion (15.1, 15.6 and 17.3 V⁻¹) followed by a dip; the scan
crosses it (query step 2), so targets above the local maximum answer at a lower VGS past the
dip. At gm/Id = 15, L = 0.5 µm the nfet has jd ≈ 2.6 A/m, gain ≈ 112 and ft ≈ 2.4 GHz.

## Building and testing

`nix develop` gives the toolchain (Rust 1.95.0 with rust-lld from the rust-overlay rev Schemify builds with,
ngspice, Xyce, the C++ toolchain). Schemify crates come in as git dependencies pinned to one
Schemify commit (`rev` in `Cargo.toml`); for work against a local Schemify checkout, add
`[patch."https://github.com/Scouren/Schemify-Plugins"]` entries pointing at its `crates/protocol/abi` and
`crates/plugins/plugin` in a `.cargo/config.toml` you do not commit.

```sh
nix develop                        # or any Rust 1.95.0 with the wasm32-unknown-unknown target and rust-lld
cargo fmt --check
cargo clippy --all-targets -- -D warnings
./build.sh                         # gmid_lut.wasm at the repository root
cargo test --no-fail-fast          # unit tests, the built guest under wasmi, Schemify's real plugin host
```

To check the plugin in the editor without a window, make a project with a `gmid.chars` that
names the sample tables in `tests/fixtures/schemify/ota/gmid/`, add this checkout from its init
file (`{ path = "<checkout>", name = "gmid", grant = { "read_project" } }`), and run a
development build of Schemify: `schemify cmd --trust <project> gmid.reload` logs
`nfet_01v8 loaded` and `pfet_01v8 loaded`.

- `./build.sh` builds `gmid_lut.wasm` for `wasm32-unknown-unknown` at the repository root
  (limit 200 KB; it is about 179 KB), byte-reproducibly: host paths are remapped. Commit the module
  with the source change; CI fails when they disagree.
- Native tests (the guest glue is `cfg(target_arch = "wasm32")`, everything else is plain Rust):
  `cargo test`. Unit tests cover the format round
  trip and malformed input, the config parser, the netlist, the `wrdata` parser and builder,
  accuracy against the analytic model (also off the nominal VDS), monotonicity (jd, ft, VGS
  fall and W grows with gm/Id; gain grows and ft falls with L), a synthetic gm/Id dip, the `_at`
  variants (equal to the plain functions at the nominal VDS), error paths, and the plausibility
  of the committed sky130 samples; for the Id/W family, accuracy against the analytic model
  from weak to strong inversion, the round trip gm/Id → Id/W → gm/Id and twin-function agreement
  on the EKV and sky130 tables (table above), Id/W keys across a gm/Id dip, a branch that ends
  where the current turns, and its negative space; for the gm/W family, the round trip and twin
  agreement on EKV (on and off the grid and nominal VDS) and sky130, gm/W keys on a row whose
  gm/W peaks and falls (rising side answers), a leaky branch end, and the negative space (out of range, cutoff, non-numeric, wrong
  arity, VDS off the axis, free fn_ids); the ESPice config rules, deck text, a recorded ESPice
  `.op`/`.ac` plot pair (`tests/fixtures/espice_op_ac.raw`), and the raw parser's negative
  space (truncation, ASCII, off-grid, unpaired or reordered plots, a header that changes).
  `tests/guest.rs` loads the built `gmid_lut.wasm` in wasmi (run `./build.sh` first) and
  drives Load → config → LUT load → characterize → spawn → 8 data files (ngspice) or one
  real-size raw file (espice) → LUT write → `schemify_call`, asserting every event fits the
  default fuel and the guest's answers equal the native `eval` on the LUT it wrote.
  `tests/host.rs` loads the committed module into Schemify's real plugin host and checks it
  composes without faults: the nightly workflow runs it against Schemify `main`, so an ABI or
  host change shows up within a day.
- Real simulators (ignored): `tests/espice.rs` characterizes FreePDK45 with both simulators and
  compares them (`GMID_FREEPDK45_LIB` = the `corners.lib` of a FreePDK45 kit installed from
  Schemify's store, PDKs tab; `ngspice` and `espice` on `PATH`), and ASAP7 with ESPice (`GMID_ASAP7_PDK` = an ASAP7 kit from the same tab, `ZIG`):
  `cargo test --test espice -- --ignored`.

## C++ library and CLI (`cpp/`)

MOSFET and BJT gm/Id characterisation tool. Runs DC sweeps via ngspice or Xyce, then generates SVG plots of the standard analog design figures of merit.

Produces 6 plots per device (7 for MOSFETs):

**MOSFET:** gm/Id vs Jd, gm, gds, intrinsic gain; VGS vs gm/Id, Id; gm/Id vs Cgg (appended last, index 6)
**BJT:** gm/Ic vs Jc, gm, intrinsic gain, beta; VBE vs gm/Ic, Ic

### Building

Requires C++23 (clang 19+ or GCC 14+), CMake 3.25+, and ninja.

```sh
nix develop            # or install deps manually
cd cpp
cmake -B build -G Ninja
cmake --build build
```

Or as a package (library + headers + `gmid_runner`, no Xyce):

```sh
nix build github:Scouren/GmIdW   # result/lib/libGmIDVisualizer.so
ctest --test-dir cpp/build                   # regression tests, no simulator needed
```

This produces two targets:

- **`libGmIDVisualizer.so`** — shared library (link into your own app; Schemify uses the wasm plugin above)
- **`gmid_runner`** — standalone CLI

### CLI usage

```sh
./build/gmid_runner \
  --model-file path/to/pdk_model.lib \
  --kind mosfet \
  --out-dir ./output
```

All flags:

| Flag | Default | Description |
|------|---------|-------------|
| `--model-file` | *required* | Path to SPICE model file |
| `--kind` | *required* | `mosfet` or `bjt` |
| `--out-dir` | *required* | Directory for SVG output |
| `--device-name` | auto-detect | Override `.model` name extraction |
| `--vgs-start` | 0.0 | VGS sweep start (V) |
| `--vgs-stop` | 1.8 | VGS sweep stop (V) — adjust for your PDK |
| `--vds-start` | 0.05 | VDS sweep start (V) |
| `--vds-stop` | 1.8 | VDS sweep stop (V) |
| `--vgs-steps` | 181 | VGS sweep points |
| `--vds-steps` | 18 | VDS sweep points |
| `--width` | 10.0 | Gate width (um) |
| `--length` | 0.18 | Gate length (um) |
| `--temp` | 27.0 | Temperature (C) |

### Library usage (C++)

```cpp
#include <gmid/lib.hpp>

gmid::SweepConfig cfg;
cfg.model_file  = "sky130.lib";
cfg.device_name = "sky130_fd_pr__nfet_01v8";
cfg.kind        = gmid::ModelKind::mosfet;
cfg.vgs_stop    = 1.8;
cfg.vds_stop    = 1.8;
cfg.work_dir    = "/tmp/gmid_work";

auto result = gmid::characterise(cfg, "/tmp/gmid_out");
if (result.ok()) {
    for (auto& plot : result.plots) {
        // plot.svg  — path to SVG file
        // plot.lut  — vector of {x, y} data points
    }
}
```

### C FFI

A C-linkage API is provided for use from Python, Zig, Rust, etc:

```c
GmidCharResult* r = gmid_characterise(
    "model.lib", NULL, "mosfet", "./out", NULL,
    0.0, 1.8, 181,    /* vgs */
    0.05, 1.8, 18,    /* vds */
    10.0, 0.18, 27.0  /* W, L, T */
);
/* use r->plots[i].svg_path, r->plots[i].lut ... */
/* MOSFET plot 6: x = gm/Id, y = total Cgg in F at width_um (BSIM cgg + overlaps,
   ngspice @m[cgg]+[cgso]+[cgdo]+[cgbo]); ft = gm / (2*pi*Cgg) with plot 1.
   0 when the model reports no cgg (non-BSIM). Plot indices 0..5 are stable. */
gmid_free_result(r);
```

### Simulator backends

- **ngspice** (default) — must be on `$PATH`
- **Xyce** — used when available; accesses internal OP parameters directly (no Cgg yet)

A backend is a type satisfying the `Simulator` concept in `cpp/include/gmid/simulator.hpp`
that returns a `SweepResult` (vgs/vds/id, plus `cgg` per point); add it to `SimulatorVar`.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE).
