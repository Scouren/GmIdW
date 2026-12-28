---@type schemify.Plugin
return {
  name = "gmid",
  module = "pyshim.wasm",
  prefix = "gmid",
  child = { "python3", "src/plugin.py" },
  grants = {
    "spawn:python3", "read_project", "write_project", "spawn:ngspice", "read:PDK_ROOT",
    "read:SPRACK_NGSPICE", "read:SPRACK_XYCE", "read:SPRACK_VACASK",
  },
}
