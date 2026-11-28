"""Characterize sky130's nfet_01v8 with ngspice and size it from the table.

SpiceRack finds the PDK's model library; ngspice runs a nested DC sweep (VGS inner, VDS
outer) over parallel instances, one per length, and writes the four OP quantities to a raw
file; gmidw reads it and builds the table.

    PDK_ROOT=~/.volare python3 examples/characterize_sky130.py

Needs ngspice on PATH, sprack and gmidw importable, and sky130A under $PDK_ROOT.
"""
import subprocess
import sprack
from gmidw import Lut, raw
from gmidw.build import build

pdk = sprack.PDK("sky130A")                      # finds the kit under $PDK_ROOT
lib, corner = pdk.entries()[0]                   # ('.../sky130.lib.spice', 'tt')

dev, vdd, lengths = "sky130_fd_pr__nfet_01v8", 1.8, [0.15, 0.5, 2.0]   # µm
inner = f"m{dev}"                                # the MOSFET inside the PDK's wrapper subckt
insts = "\n".join(f"X{n} d g 0 0 {dev} W=1 L={l} nf=1" for n, l in enumerate(lengths, 1))
ops = [f"@m.x{n}.{inner}[{q}]" for n in range(1, len(lengths) + 1) for q in ("id", "gm", "gds", "cgg")]
open("sweep.sp", "w").write(f"""* {dev} gm/Id sweep
.option scale=1.0u
.lib "{lib}" {corner}
{insts}
Vg g 0 0
Vd d 0 0
.control
save {' '.join(ops)}
dc Vg 0 {vdd} {vdd / 72} Vd {vdd / 12} {vdd} {vdd / 12}
write sweep.raw
.endc
.end
""")
subprocess.run(["ngspice", "-b", "sweep.sp"], check=True, capture_output=True)

plot = raw.read(open("sweep.raw", "rb").read())[0]
vgs = [vdd * k / 72 for k in range(73)]
vds = [vdd * k / 12 for k in range(1, 13)]
def col(q):                                      # ngspice names the current i(@m...[id])
    name = "i(@m.x{n}.%s[id])" % inner if q == "id" else "@m.x{n}.%s[%s]" % (inner, q)
    return [v for n in range(1, len(lengths) + 1) for v in plot.vector(name.format(n=n))]
lut = build("nfet_01v8", "n", vdd, [l * 1e-6 for l in lengths], 1e-6, vgs, vds,
            col("id"), col("gm"), col("gds"), col("cgg"), provenance=f"sky130 {corner}, ngspice")
lut.save("nfet_01v8.glut")
print(f"W = {lut.w(gm_id=15, l=0.5e-6, id=10e-6) * 1e6:.4f} um at gm/Id 15, L 0.5 um, Id 10 uA")
