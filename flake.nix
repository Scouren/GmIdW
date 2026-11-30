{
  description = "GmIdW: gm/Id sizing from characterized lookup tables";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        gmidw = pkgs.python3Packages.buildPythonPackage {
          pname = "gmidw";
          version = "0.2.1";
          pyproject = true;
          src = ./.;
          build-system = [ pkgs.python3Packages.setuptools ];
          nativeCheckInputs = [ pkgs.ngspice ];
          checkPhase = "python -m unittest discover -s tests -v";
        };
      in {
        packages.default = gmidw;
        checks.default = gmidw;
        devShells.default = pkgs.mkShell {
          # No PYTHONPATH: python/ is the package itself; a checkout imports it through
          # tests/_src.py, as cktImg's and SPRack's do through tools/_src.py.
          packages = [ pkgs.python3 pkgs.ngspice ];
        };
      });
}
