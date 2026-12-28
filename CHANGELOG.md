# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). 0.2.0 is the first tagged release; the
history before it is listed by date under it, newest first.

## [Unreleased]

### Changed
- The Schemify plugin in `schemify/` is described in Lua: `config/plugin.lua` and `config/tools.lua` in
  place of `schemify.project` and `tools.records`, with `config/skill.md` and `src/plugin.py`. It needs
  the Schemify after 1.0.

## [0.3.0] - 2026-12-01

### Added
- `gmid.point {device, by, at, l, id, vds}`: one tool for every sizing question, up to 64 rows over
  targets (gm/Id, Id/W, gm/W, or W for a current) and lengths, with gm_id, jd, gm_w, w, gm, gds, vgs,
  vdsat, fT, gm·ro and Cgg/W. A row outside the table says `extrapolated` and why, with no values;
  `range` gives what the table answers and `l_grid` the characterized lengths. `Library.points`.
- Vdsat: `characterize` records the model's own Vdsat (`vdsat`, PSP103 `vdss`); `Lut.vdsat` and
  `Lut.vdsat_at`. Such a table is `.glut` version 3, which GmIdW before 0.3.0 does not read; a table
  without Vdsat stays version 2, byte for byte. `Lut.key_range`: what a key answers at an L and VDS.

### Changed
- `gmid.lookup`, `idw.lookup`, `gmw.lookup` and `gmid.size` are deprecated: their docs name
  `gmid.point`. They answer exactly as before, and so do all the `gmid.*` expression functions
  (the 18,423 golden queries, bit for bit).
- The package version is part of `characterize`'s cache key, so tables are characterized once more.

## [0.2.1] - 2026-11-29

### Schemify plugin
- The manifest uses Schemify's wasm shim form: `path pyshim.wasm` with `child python3 plugin.py`
  and `grant spawn:python3`, in place of `runtime process` and `argv`, which Schemify now refuses.
  Schemify installs `pyshim.wasm` beside the package; `plugin.py` speaks the same JSON lines.

## [0.2.0] - 2026-11-29

### Schemify plugin
- `schemify/skill.md` (under 1 KiB) tells Schemify's agent how to size with the package; the
  detail it used to carry (the `gmid.chars` record, the expression functions) is in the tool docs
  of `schemify/tools.records`.
- `schemify/` is the Schemify plugin package (a process plugin: `schemify.project`, `tools.records`,
  `plugin.py`, a thin shim over the process-plugin protocol). Its tools are `gmid.lookup` (key
  gm/Id), `idw.lookup` (key Id/W), `gmw.lookup` (key gm/W), `gmid.size` and `gmid.characterize`;
  the expression functions are `gmid.w`, `jd`, `vgs`, `gm`, `gds`, `gain`, `ft`, `l`, their `_at`
  forms and the `_jd` and `_gmw` families. Kit files a characterization opens are reported in `reads`.
- `gmidw.Library` holds the logic: a project's `gmid.chars` devices, the functions and tools.
  `Lut.at(key, x, l=, vds=)` is `point()` with the key named by a string.

### Simulator-agnostic characterize
- `characterize(..., sim="ngspice"|"xyce"|"vacask")` through SPRack's dialects; a gm/gds consistency check against the table's own id slope; cgg refused where a simulator lacks it. See README.

### Pure-Python library (2026-11-28)
- GmIdW is now the `gmidw` Python package (standard library only, Python ≥ 3.10): `Lut` with
  `point(gm_id= | jd= | gm_w=, l, vds)`, `w(...)`, `clamp_l`, `gm_id_range`, `.glut` v2
  `load`/`save`; `gmidw.raw.read` for SPICE raw files; `gmidw.build.build` from simulator values.
- Answers are bit-identical to the Rust plugin on 18,423 golden queries (`tests/golden/`).
- Removed: the Rust Schemify plugin (wasm guest), the C++ library and `gmid_runner` CLI, the
  `gmid.chars` config and the simulator-specific netlist generators. Characterization moves to
  SpiceRack-written testbenches; `examples/characterize_sky130.py` shows the flow today.

### gm/W sizing (2026-11-27)

#### Added

- gm/W-driven sizing: a third function family keyed by transconductance density gm/W (S/m):
  `gmid.vgs_gmw`, `gmid.gm_id_gmw`, `gmid.jd_gmw` (`(dev, gm_w, l)`), `gmid.w_gmw` (W = gm /
  gm_w), `gmid.id_gmw` (Id = gm / (gm/Id)), `gmid.gds_gmw` (`(dev, gm_w, l, gm)`),
  `gmid.gain_gmw`, `gmid.ft_gmw`, and their `_gmw_at` variants with |VDS| last.
- `Lut::point_gmw` / `Lut::point_gmw_at`; `Miss::GmW`. Branch rule: the low-VGS answer, on the
  rising branch that ends at the row's gm/W peak (past it the same gm/W costs more current);
  the branch ends at cutoff or where leakage makes gm/W rise again. The cell fraction is solved
  in log gm/W; between L rows the key is carried as `gm_w·l/l_row` (gm/W ∝ 1/L at fixed gm/Id).
  Round trip through the gm/Id family: 5.4e-16 on the grid, 1.1e-4 off it (EKV); 3.9e-16 on
  the sky130 rows.

#### Changed

- `FN_STRIDE` 32 → 64 (45 functions). fn_ids from generation 1 on change; they are never stored.
- Geometric interpolation returns its far end exactly at `t = 1` (it could miss by an ulp, which
  put a gm/Id point at the bottom grid VGS just outside the gm/W branch).

### Documentation (2026-11-14)

- README: a plain description and example up front; Install covers the built-in copy (store
  *Enable*, `builtin = "gmid"`, a project init file) and running a specific commit or a local
  checkout. It no longer tells users to put `plugin` records in a project manifest, which
  Schemify ignores. Added the development commands and a headless check; links to Schemify's
  public spec documents in place of internal references.
- This changelog in Keep a Changelog form.

### Id/W sizing (2026-11-06)

#### Added

- Id/W-driven sizing: a second function family keyed by current density Id/W (A/m) instead of
  gm/Id, on the same tables: `gmid.vgs_jd`, `gmid.gm_id_jd`, `gmid.w_jd`, `gmid.gm_jd`,
  `gmid.gds_jd`, `gmid.gain_jd`, `gmid.ft_jd` (`(dev, jd, l[, id])`) and their `_jd_at`
  variants with |VDS| last. Same names as the gm/Id family with `_jd` before `_at`, same
  argument order, so a docs page switches flow by renaming the call; `gmid.gm_id_jd` is the
  inverse of `gmid.jd`. W in the Id/W flow is `id / jd` directly (`gmid.w_jd`).
- `Lut::point_jd` / `Lut::point_jd_at`: the inverse lookup. VGS by scanning Id/W down from the
  highest VGS (Id/W is monotone in VGS, so a gm/Id dip has one answer per Id/W; the branch ends
  at cutoff or where leakage makes the current rise again), the cell fraction solved in log
  Id/W on the curve the gm/Id lookup walks (exact inverse on grid lengths: 4e-16 on the EKV
  oracle, 1e-16 on the sky130 samples), the Id/W key carried to each L row as `jd·l/l_row`
  between rows (agreement 3.2e-5 on EKV; on sky130 2.6 % nfet, 6 % pfet in gm/Id, within
  1.6 / 6.4 mV in VGS). `Point` gains `gm_id`; `Miss` gains `Jd`.
- README: the two flows, the inverse-lookup method and its accuracy, a 5-transistor OTA input
  pair sized both ways (same W).

#### Changed

- `FN_STRIDE` is 32 (was 16): 29 functions. fn_ids are generation-scoped and never stored, so
  docs pages are unaffected; the module's hash changes, so the cached values in designs are rewritten once.
- A failed simulator run no longer copies the tail of the simulator's output into the log (it
  can quote proprietary PDK model files): the output goes to `.schemify/gmid/work/<dev>.log`
  and the log names that file.

### 2026-11-07

- Changed: the SDK dependencies come from the public Scouren/Schemify-Plugins repository (same
  rev 39da966), and every URL names the Scouren organization (formerly OpenFAT). Module rebuilt.

### 2026-11-06

- Changed: built against Schemify 39da966d, the public SDK commit (`BodyLine::Attr` became a
  struct variant). Module rebuilt.

### 2026-10-29 to 2026-11-02

- Changed: repository references point at the OpenFAT organization; module rebuilt for the new
  dependency path.

### 2026-10-18

- Changed: the Schemify plugin `gmid-lut` became the root crate of this repository, with its
  history; the C++ library and `gmid_runner` CLI moved under `cpp/` as a secondary interface.
- Added: reproducible `build.sh` (host paths remapped, 200 KB limit), CI that checks the
  committed module against a rebuild, `tests/host.rs` loading it into Schemify's real plugin
  host, and a nightly job against Schemify's main branch.
- Changed: Rust 1.95 from rust-overlay, as Schemify builds with.

### 2026-10-10 to 2026-10-12

- Added: the gm/Id plugin. Expression functions `gmid.vgs`, `gmid.jd`, `gmid.w`, `gmid.gm`,
  `gmid.gds`, `gmid.gain`, `gmid.ft` over per-device lookup tables (`.glut`), loaded from
  `gmid.chars`, and characterization with ngspice (**Tools → gm/Id: characterize devices**).
- Added: `_at` variants that query at any VDS on the table's axis; the VGS scan crosses a dip
  in gm/Id, so pfet bins reach higher gm/Id targets.
- Added: `gmid.l(dev, l)`, which clamps a length into the table's range; the `id` attribute
  names the drain-current operating point (`ids` for BSIM-CMG through OSDI).
- Added: characterization with ESPice (`sim espice`), reading terminal currents through 0 V
  ammeters since ESPice has no device operating-point vectors.

### 2026-10-04

- Added: total gate capacitance (Cgg) as MOSFET plot 6 in the C++ tool; `packages.default` in
  the flake (library, headers, `gmid_runner`).
- Fixed: empty PMOS and PNP tables, and a crash on a relative `model_file`.

### 2026-04-11 to 2026-04-14

- Added: the standalone gm/Id visualizer in C++: DC sweeps through ngspice or Xyce and SVG plots
  of the standard figures of merit, with integration tests against ngspice, Xyce and volare.
