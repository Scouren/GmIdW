![GmIdW](icon.png)

# GmIdW

Size MOSFETs by the gm/Id method in Python. You characterize a device once into a lookup
table. GmIdW then turns a target into a width, a gate voltage, a gain or a transit frequency.
The target is a gm/Id, a current density Id/W or a transconductance density gm/W, together
with a length.

```python
from gmidw import Lut

nfet = Lut.load("nfet_01v8.glut")
nfet.w(gm_id=15, l=0.5e-6, id=10e-6)        # 3.8814e-06 m
```

The package is pure Python, standard library only, and needs Python 3.10 or newer. It reads
and writes tables, and it reads the SPICE raw files that ngspice, Xyce, ESPice and VACASK
write. With SPRack and ngspice it can also characterize a PDK's devices itself; see [Making a table](#making-a-table).
[SPRack](https://github.com/Scouren/SPRack) finds a PDK's model files for the sweep.

## Install

```sh
pip install git+https://github.com/Scouren/GmIdW
```

Or, with Nix, `nix develop` opens a shell with Python and ngspice. `nix build` builds the
package and runs the tests.

## Quick start

The repository has two sample tables for sky130 at the tt corner, 27 °C and VDD 1.8 V. They
were simulated with ngspice 44.2 at L = 0.15, 0.18, 0.25, 0.5, 1, 2, 4 and 8 µm, and they are
in `tests/fixtures/schemify/ota/gmid/`:

```python
from gmidw import Lut

nfet = Lut.load("tests/fixtures/schemify/ota/gmid/nfet_01v8.glut")

p = nfet.point(gm_id=15, l=0.5e-6)   # the operating point at gm/Id = 15 1/V, L = 0.5 µm
p.vgs                                # 0.7184 V
p.jd                                 # 2.5764 A/m   (Id/W; 1 A/m = 1 µA/µm)
p.gain                               # 112.21       (gm/gds)
p.ft                                 # 2.4146e9 Hz  (gm / 2π·Cgg)

nfet.w(gm_id=15, l=0.5e-6, id=10e-6) # 3.8814e-06 m for 10 µA
```

All values are in SI units: L and W in metres, currents in amperes, densities per metre of
width. A p-channel table stores magnitudes, so |VGS| and |Id| are positive.

## Three ways to size

There is one table and one query. You pick the quantity you want to fix with a keyword:

| Flow | You fix | Call | W is |
|---|---|---|---|
| gm/Id-driven | gm/Id (1/V), L, Id | `lut.w(gm_id=15, l=0.5e-6, id=10e-6)` → 3.8814 µm | Id / (Id/W) |
| Id/W-driven | Id/W (A/m), L, Id | `lut.w(jd=2.576, l=0.5e-6, id=10e-6)` → 3.8820 µm | Id / (Id/W) |
| gm/W-driven | gm/W (S/m), L, gm | `lut.w(gm_w=38.6, l=0.5e-6, gm=150e-6)` → 3.8860 µm | gm / (gm/W) |

- **gm/Id-driven** is Jespers and Murmann's default.
- **Id/W-driven** still places a device in weak inversion, where gm/Id flattens out towards
  1/(n·UT). Typical density targets are about 0.1 A/m for deep weak and 10 A/m for deep
  strong inversion.
- **gm/W-driven** starts from a required gm, for example one set by a GBW or a noise floor.
  `lut.point(gm_w=38.6, l=0.5e-6).gm_id` gives the gm/Id, and gm divided by it gives the
  current the device costs.

`point()` answers the same three keywords and returns a `Point` with the other quantities:

| Field | Meaning |
|---|---|
| `vgs` | \|VGS\| (V) |
| `gm_id` | gm/Id (1/V) |
| `jd` | \|Id\|/W (A/m) |
| `gm_w`, `gds_w`, `cgg_w` | gm, gds and Cgg per metre of width (S/m, S/m, F/m) |
| `gain` | gm/gds (V/V) |
| `ft` | gm / (2π·Cgg) (Hz) |

Each quantity scales with a device's width or current: gm is `p.gm_id * id` and gds is
gm / `p.gain`. V* = 2·Id/gm is `2 / p.gm_id`. `lut.vdsat_at(p.vgs, l=…, vds=…)` is the model's own Vdsat, when the table records
it (tables `characterize` made since 0.3.0, for a model that reports one), else `None`: it is never
computed from the other columns.

Pass `vds=` to evaluate at another |VDS| on the table's axis. The default is the table's
nominal VDS, `lut.vds_nom`, which is VDD/2:

```python
nfet.point(gm_id=15, l=0.5e-6, vds=0.6).gain    # 91.70
```

`lut.clamp_l(l)` brings a length into the table's range. This is useful for PDKs with a
fixed gate length, such as ASAP7's 21 nm.

### When there is no answer

Anything a table can't answer raises `gmidw.Miss`, a `ValueError`. Its `kind` attribute says
which input was at fault: `"l"`, `"vds"`, `"gm_id"`, `"jd"` or `"gm_w"`.

```python
from gmidw import Miss

try:
    nfet.point(gm_id=40, l=0.5e-6)   # above the highest gm/Id this length reaches
except Miss as e:
    e.kind                           # "gm_id"
```

There is no extrapolation:
- An L outside the table misses. A relative slack of 1e-9 absorbs rounding such as `0.5e-6`
  vs `5e-7`.
- So does a VDS off the VDS axis (with a slack of 1 nV).
- So does a target the device can't reach at that length.

`lut.gm_id_range(i)` gives the gm/Id range that L row `i` can answer.

## Making a table

A table holds the per-width Id, gm, gds and Cgg of one device on an (L, VDS, VGS) grid.
`gmidw.build.build` makes one from the per-instance values a simulator reports, and
`gmidw.raw.read` reads those values from a SPICE raw file.

### With SPRack and ngspice

[`examples/characterize_sky130.py`](examples/characterize_sky130.py) characterizes sky130's
nfet_01v8 end to end:
- SPRack finds the model library and corner.
- ngspice sweeps VGS inside VDS for one instance per length and writes the four
  operating-point quantities to a raw file.
- GmIdW builds the table.

Its table gives W = 3.8814 µm at gm/Id = 15, bit for bit the same as the sample table.

```python
import sprack
from gmidw import raw
from gmidw.build import build

lib, corner = sprack.PDK("sky130A").entries()[0]    # model library under $PDK_ROOT, corner "tt"
# ... write a deck that .lib's it, sweep `dc Vg 0 1.8 0.025 Vd 0.15 1.8 0.15`,
#     save @m.x<n>.msky130_fd_pr__nfet_01v8[id|gm|gds|cgg], `write sweep.raw` ...

plot = raw.read(open("sweep.raw", "rb").read())[0]
lut = build("nfet_01v8", "n", 1.8, lengths_m, 1e-6, vgs, vds,
            id, gm, gds, cgg, provenance="sky130 tt, ngspice")
lut.save("nfet_01v8.glut")
```

ngspice names the saved drain current `i(@m.x1.…[id])`, but gm, gds and Cgg as
`@m.x1.…[gm]` and so on, without the `i(…)`. `plot.vector(name)` looks names up regardless
of case.

### From any other simulator

`build(name, polarity, vdd, lengths, width, vgs, vds, id, gm, gds, cgg, provenance)` takes
the swept axes as the simulator applied them, negative for a p-channel device. The four value
lists are laid out [length][vds][vgs], with VGS innermost, and can have any sign. It stores
|q| / width as f32 and validates the axes and counts.

If the values are already per width, `Lut.from_arrays(...)` takes the table's fields
directly. Either way, `save()` writes the table and `Lut.load()` reads it back.

### Characterizing a PDK: `characterize`

`gmidw.characterize` does the SPRack flow above for any MOSFET of a PDK. `sim=` is passed to
SPRack as the dialect: SPRack writes the deck (`Circuit.job`), runs it (`sprack.run`), names the
saved vectors (`sprack.vector_name`) and its version line goes into the cache key
(`sprack.tool_version`); GmIdW reads the raw file with `gmidw.raw`. GmIdW holds no list of
simulators: when SPRack cannot write, plan or run one (unknown dialect, a program not found, a
dialect whose output naming is unverified such as Spectre or HSPICE), its `SprackError` comes
through unchanged. The programs are found by SPRack (`$SPRACK_NGSPICE`, `$SPRACK_XYCE`,
`$SPRACK_VACASK`, else `PATH`). It needs `sprack` importable.

What is verified (ASAP7 `nmos_rvt`, BSIM-CMG through OSDI, ngspice vs Xyce 7.10 vs VACASK): the
tables agree to 7.5e-6 (id; Xyce's lead current adds its gmin) and 1e-7 (gm, gds, cgg) above 1 %
of the peak current; VACASK and ngspice run the same OSDI module and agree exactly. Xyce and
VACASK record the nested sweep like ngspice (VGS fastest, VDS outer), checked against the sweep
axis on every run. Refused, never estimated:

- **cgg**: Xyce's BSIM4 reports no `cgg` (nor `cgb`, so `cgs + cgd + cgb` is unavailable);
  `characterize` raises and names ngspice as the alternative.
- **A wrong gm or gds**: before building, the reported gm is compared with the finite-difference
  slope dId/dVGS of the same table in strong inversion (id >= 0.3 of its row maximum; median
  ratio), and gds with dId/dVDS when the grid has at least 6 VDS steps. Accepted 0.8..1.25 (gm) and
  0.7..1.4 (gds). Measured under ngspice on sky130, IHP, ASAP7, gf180 and FreePDK45, default
  grids: gm 1.000..1.075, gds 0.93..1.08. VACASK's BSIM4 gm comes out at 0.51 and is refused.
- A simulator that aborts on a quantity name the model lacks: one tiny run per name finds which; the
  first of `id`, `ids`, `i_d` that runs is the drain current, and a missing `gm`, `gds` or `cgg` is an
  error naming it.

The cache key includes the simulator and its version line (VACASK reports none, so its resolved
program path stands in).

```python
import sprack, gmidw

pdk = sprack.PDK("sky130A")                       # kit under $PDK_ROOT
mos = [d for d in pdk.devices.values() if d.cls in ("nmos", "pmos")]
luts = gmidw.characterize(pdk, mos, corner="tt", temp=27.0)    # {Device.short: Lut}
luts["nfet_01v8"].w(gm_id=15, l=0.5e-6, id=10e-6)

for dev, lut in gmidw.characterize_iter(pdk, mos):  # one at a time, as each finishes
    if isinstance(lut, Exception):                  # e.g. a device whose VDD the PDK doesn't give
        print(dev.name, lut)
    else:
        lut.save(f"{dev.short}.glut")               # saving is yours; characterize writes only its cache
```

- **Sweep.** One deck per device, with one instance per length on shared nodes, a nested DC
  sweep (VGS from 0 to VDD in `vgs_steps=72` steps inside VDS from VDD/`vds_steps` to VDD,
  `vds_steps=12`), and the four operating-point values saved from the model (id, gm, gds, cgg;
  `ids` for IHP's PSP103 and ASAP7's BSIM-CMG, whose OSDI instances are `@n<k>`). p-channel devices sweep negative voltages and the table stores
  magnitudes. Vdsat (`vdsat`, or PSP103's `vdss`) is recorded beside them when the model reports it.
  VDD is `Device.vdd`; a device without one gives a `ValueError` naming it
  (`characterize` raises the first error, `characterize_iter` yields it and continues).
- **Lengths.** `lengths=[...]` in metres, else the model's length range from `params["l"]`:
  one length if min equals max, else 8 log-spaced points from min to min(max, 50·min). A model
  with a card length and no range (ASAP7, `l = 21 nm`) uses that one length. Otherwise (IHP) it
  needs `lengths=`.
- **Size.** A planar device is simulated at `width` (default 1 µm) and the table is per metre of
  it. A FinFET (`Device.fin_width` set) is simulated at `nfin` fins (default 14) and normalised
  by `nfin * fin_width`, so a fin count is
  `math.ceil(lut.w(gm_id=..., l=..., id=...) / dev.fin_width)`.
- **Units.** Instance sizes are written in the PDK's `scale` (sky130: micrometres, with
  `.options scale=1u`).
- **Provenance.** PDK, corner, temperature, the ngspice version line, "OP values", the size and
  the device name, for example `sky130A tt, 27 C, ngspice-44.2, OP values, W=1e-06 m, sky130_fd_pr__nfet_01v8`.
- **Cache.** Tables are cached in `$XDG_CACHE_HOME/gmidw` (else `~/.cache/gmidw`); `cache_dir=`
  picks another directory and `cache_dir=False` turns it off. The key covers the gmidw version,
  ngspice version, PDK, corner, temperature, device, lengths, size, steps, scale, and the SHA-1
  of every file the PDK's libraries read, `.include`d and `.lib`'d ones too, plus a simulator
  module the manifest provides (`PDK.sources("ngspice")`), so editing any of them is a miss.
  A corrupt cache file is recomputed.
- **Jobs.** `jobs=` devices run at once (default: CPU count).
- **Failure.** If ngspice fails, the error names the log in a temporary directory that is kept.

### FinFETs: ASAP7

ASAP7's BSIM-CMG needs an OSDI module that ngspice loads (`pre_osdi`); SPRack's manifest
takes it from `$BSIMCMG_OSDI` (built from the flake: `nix build .#bsimcmg-osdi`), and the kit
from `$ASAP7_ROOT`.

```python
pdk = sprack.PDK("asap7")                # $ASAP7_ROOT, $BSIMCMG_OSDI
dev = pdk.devices["nmos_rvt"]            # fin_width 70.5 nm, vdd 0.7
lut = gmidw.characterize(pdk, [dev], temp=25)["nmos_rvt"]   # L = the card's 21 nm, 14 fins
fins = math.ceil(lut.w(gm_id=10, l=21e-9, id=100e-6) / dev.fin_width)   # 12
```

`temp=25` is the kit's own nominal temperature (the deck also sets `tnom=25` for an HSPICE
PDK). With `ASAP7_ROOT` and `BSIMCMG_OSDI` set, `tests/test_characterize.py` measures at
gm/Id = 10, L = 21 nm: nmos_rvt VGS 0.440 V, gain 26.6, fT 312 GHz, and 12 fins for 100 µA.

Measured: sky130A nfet_01v8 and pfet_01v8 at the eight lengths above reproduce the sample
tables to 1.2e-7 relative (the golden files went through ngspice's text output), and the nfet
gives W = 3.8813910462992726e-06 m at gm/Id 15, L 0.5 µm, Id 10 µA, the same as the sample table.
One sky130 device with 8 lengths takes about 4 s. IHP's `sg13_lv_nmos` works with `lengths=`.
FinFET sizing is covered by unit tests only; no FinFET kit was simulated.

## How a query works

Every lookup goes through the same five steps:

1. The two VDS rows that bracket the requested VDS are blended linearly.
2. VGS is found by an inverse lookup of the key along VGS, scanning down from the highest
   VGS:
   - **gm/Id:** the scan stops at the first VGS where gm/Id reaches the target. A local dip in
     moderate inversion, which some sky130 pfet bins show, is crossed. Cutoff ends the row.
   - **Id/W:** Id/W falls with VGS, so every target has one answer. The branch ends at cutoff,
     or where leakage makes the current rise again.
   - **gm/W:** gm/W can peak and fall at high VGS, from mobility degradation and velocity
     saturation. The answer is always on the low-VGS side of the peak, because past it the
     same gm/W costs more current at a lower gm/Id.
3. Inside the bracketing VGS cell, VGS and gm/Id are interpolated linearly. Id, gm, gds and Cgg
   are interpolated geometrically, which is exact for the exponential weak-inversion current.
   All three keys walk the same curve, so on a grid length each lookup is the exact inverse of
   the others.
4. The two L rows that bracket `l` are blended in log L: quantities geometrically, VGS
   linearly. This is exact for the power laws jd ∝ 1/L and ft ∝ 1/L². An Id/W or gm/W key is
   first carried to each row as `key·l/l_row`. A length on the grid uses that row alone.
5. Results are given per metre of width. `w()` is the only call that divides by the current.

### Accuracy

The tests compare against a synthetic EKV device (`tests/ekv.py`) sampled on a realistic grid,
from weak to strong inversion, at grid and off-grid L:
- Every gm/Id-keyed quantity is within 2 % of the exact answer (worst measured 1.5 %), and VGS
  within 2 mV.
- The Id/W-keyed functions agree within 0.12 %.

Round trips between the flows (gm/Id → Id/W → gm/Id, and gm/Id → gm/W → gm/Id) agree to about
1e-16 on a grid length. Between grid lengths the two flows blend two different row points. On
the sky130 tables they then differ by up to 2.6 % in gm/Id for the nfet and 6 % for the pfet,
near the weak-inversion peak, where gm/Id barely moves with Id/W. If you need the flows to
match exactly, pick L on the table's grid.

These Python answers are bit-identical to the Rust implementation they were ported from, on
18,423 golden queries (`tests/golden/queries.tsv`).

## `.glut` format

A `.glut` file is little-endian with no padding. Version 2 has four data blocks; version 3 has a
fifth, Vdsat (V), and is written only for a table that records it. Older GmIdW reads version 2 only.

| Field | Type |
|---|---|
| magic `GLUT` | 4 bytes |
| version = 2 or 3 | u32 |
| polarity (0 n, 1 p) | u8 |
| vdd (V), nominal VDS (V) | f64, f64 |
| device name | u16 length + UTF-8 (≤ 256) |
| provenance | u16 length + UTF-8 (≤ 4096) |
| nL, nVDS, nVGS | u16 × 3 (each ≤ 4096, product ≤ 2^22) |
| L (m), VDS (V), VGS (V) axes | f64 × (nL + nVDS + nVGS), strictly ascending |
| id/W (A/m), gm/W (S/m), gds/W (S/m), Cgg/W (F/m), in v3 Vdsat (V) | f32 × cells each, cell `((l·nVDS)+d)·nVGS+g` |

The decoder checks every declared size against the caps and against the bytes present. It
rejects trailing bytes, non-finite values, unsorted axes and a nominal VDS outside the VDS
axis, and it raises only `ValueError`. The format is binary because a table is about 30k
numbers per quantity: as text it would be about 3.5 times larger.

## Development

```sh
nix develop                             # or any Python ≥ 3.10, plus ngspice for the simulator tests
python3 -m unittest discover -s tests   # tests
```

The tests that run ngspice skip themselves when ngspice or `~/.volare/sky130A` is missing.

## License

MIT, see [LICENSE](LICENSE).

## Schemify plugin

`schemify/` is a Schemify plugin package: `config/` describes it in Lua, and Schemify starts
`src/plugin.py` as a child process and talks to it in lines of JSON; `gmidw.Library` answers. A project lists its devices in
`gmid.chars` (`device <name>`, `lut <file>`, and for `characterize` `pdk <kit>` and `cell <key>`).
The tools are `gmid.point` (below) and `gmid.characterize`; `gmid.lookup`, `idw.lookup`,
`gmw.lookup` and `gmid.size` are its deprecated single-row forms and still answer. Expressions call
`gmid.w("nmos", 12, 0.5u, 10u)` and the other functions listed in `python/library.py`. Tests:
`tests/test_library.py` and `tests/test_plugin.py`.

### `gmid.point`: one sizing query

```json
{"device":"nmos","by":"gm_id","at":["8","12","16"],"l":["150n","0.5u"],"id":"10u","vds":null}
```

One row per length in `l` and target in `at`, 64 rows at most. `by` names what `at` fixes: `gm_id`
(1/V), `jd` (Id/W, A/m), `gm_w` (gm/W, S/m) or `width` (m, which needs `id`). Numbers are text with
an optional SPICE suffix (`0.5u`; an upper-case `M` is refused: milli or mega). A row:

| Field | Unit | |
|---|---|---|
| `l`, `gm_id`, `jd`, `gm_w` | m, 1/V, A/m, S/m | the target and the other two keys |
| `w`, `gm`, `gds` | m, S, S | with `id` (A) |
| `vgs`, `vdsat` | V | magnitudes; `vdsat` is the model's own, null when the table has none |
| `ft`, `gain`, `cgg_w` | Hz, V/V, F/m | transit frequency, gm·ro, Cgg per width |
| `extrapolated` | | true: outside the table; the row has no values and `why` says what answers |

`range` gives the table's L and VDS axes and, for each `l`, the interval of `at` it answers. Nothing
is extrapolated. The answer is per metre of width of the characterized instance (1 µm by default): a
kit whose model has width bins differs from it at another W, so simulate the sized device.

`l_grid` lists the characterized lengths, and `notes` says when a row's length is between them.

Checked against ngspice on sky130A tt, 27 °C, nfet_01v8 and pfet_01v8, gm/Id 8, 14 and 20, with the
eight-length table (`PointSim` in tests/test_characterize.py simulates each row's bias directly):

| | gm/Id, Id/W, fT, Cgg/W, gm·ro, Vdsat | W for a current at the same gm/Id | VGS |
|---|---|---|---|
| L = 0.5 µm, on the grid | within 1 % (worst 0.5 %) | within 0.5 % | within 1 mV |
| L = 0.7 µm, between 0.5 and 1 µm | Id/W 11 %, gm·ro 25 %, fT 8 %, Vdsat 3 % | within 2.2 % | within 6 mV |
| L = 0.35 µm, between 0.25 and 0.5 µm (not in the test) | gm·ro 14 % | within 12.2 % | within 27 mV |

The off-grid error is the kit's: sky130's BSIM4 changes bin between those lengths, and a blend of
the two rows can not see it. Characterize the lengths a design uses (`l 0.35 0.5 1` in
`gmid.chars`).
