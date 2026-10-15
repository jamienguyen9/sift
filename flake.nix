{
  description = "Sift: find and fix text problems in EPUB files, in a terminal UI";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      inherit (nixpkgs) lib;
      # nixos-unstable no longer supports Intel Macs (x86_64-darwin).
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAllSystems = f: lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      # The version and the minimum versions live in one place: pyproject.toml.
      pyproject = lib.importTOML ./pyproject.toml;
      inherit (pyproject.project) version;

      # Only what the build needs, so editing docs doesn't trigger a rebuild.
      src = lib.fileset.toSource {
        root = ./.;
        fileset = lib.fileset.unions [
          ./pyproject.toml
          ./README.md
          ./src
          ./tests
        ];
      };

      # Python dependencies, mirroring pyproject.toml.
      deps = ps: [
        ps.lxml
        ps.rich
        ps.textual
        ps.pyspellchecker
        ps.pygments
        ps.markdown-it-py
        ps.fonttools
        ps.brotli
      ];
      hunspellDeps = ps: [ ps.spylls ];
      grammarDeps = ps: [
        ps.language-tool-python
        ps.requests
        ps.urllib3
        ps.idna
        ps.certifi
        ps.tqdm
      ];
      devDeps = ps: [
        ps.pytest
        ps.pytest-asyncio
      ];

      # Security fixes nixpkgs lacks yet; each switches itself off once nixpkgs catches up.
      # The check sits inside each value: making the names depend on versions recurses forever.
      securityUpdates = pkgs: _final: prev: {
        # CVE-2026-97687, CVE-2026-97688, CVE-2026-97689 (used by the grammar extra)
        urllib3 =
          if lib.versionOlder prev.urllib3.version "2.8.0" then
            prev.urllib3.overridePythonAttrs (_old: rec {
              version = "2.8.0";
              src = pkgs.fetchFromGitHub {
                owner = "urllib3";
                repo = "urllib3";
                tag = version;
                hash = "sha256-/EABIEAZDr5936K5Utjlx0nsGHWsHoimqC6dGDuOJAo=";
              };
            })
          else
            prev.urllib3;
      };
      pythonFor =
        pkgs:
        let
          python = pkgs.python3.override {
            self = python;
            packageOverrides = securityUpdates pkgs;
          };
        in
        python;

      # Minimum versions from pyproject.toml: "lxml>=6.1.0" -> { name = "lxml"; floor = "6.1.0"; }
      parseFloor =
        req:
        let
          m = builtins.match "([A-Za-z0-9_.-]+)(\\[[^]]*])? *>= *([0-9][0-9.]*).*" req;
        in
        if m == null then
          null
        else
          {
            name = lib.toLower (builtins.replaceStrings [ "_" "." ] [ "-" "-" ] (builtins.elemAt m 0));
            floor = builtins.elemAt m 2;
          };
      floorsOf = reqs: lib.filter (r: r != null) (map parseFloor reqs);
      extras = pyproject.project.optional-dependencies;
      # Packages in a Python set that are missing or older than our minimum (usually a CVE fix).
      tooOld =
        ps: reqs:
        map (r: "${r.name} (has ${ps.${r.name}.version or "none"}, needs >= ${r.floor})") (
          lib.filter (r: !(ps ? ${r.name}) || lib.versionOlder ps.${r.name}.version r.floor) reqs
        );

      # Programs Sift calls when they are on PATH: kepubify makes the best KEPUB files
      # (where it isn't packaged, Sift uses its built-in converter).
      runtimeTools = pkgs: lib.filter (lib.meta.availableOn pkgs.stdenv.hostPlatform) [ pkgs.kepubify ];

      mkSift =
        pkgs:
        {
          withHunspell ? true, # second dictionary: fewer false spelling flags
          withGrammar ? false, # LanguageTool grammar checks (--grammar); adds Java
        }:
        let
          # The grammar extra talks to the network: use the set with security updates.
          ps = if withGrammar then (pythonFor pkgs).pkgs else pkgs.python3Packages;
        in
        ps.buildPythonApplication {
          pname = "sift";
          inherit version src;
          pyproject = true;

          build-system = [ ps.setuptools ];
          dependencies =
            deps ps ++ lib.optionals withHunspell (hunspellDeps ps) ++ lib.optionals withGrammar (grammarDeps ps);

          # The full test suite runs during the build (about 2 minutes).
          nativeCheckInputs = devDeps ps ++ [ ps.pytestCheckHook ];
          preCheck = ''
            # Tests write settings and saved scans; give them a writable home.
            export HOME=$(mktemp -d)
          '';
          pythonImportsCheck = [ "sift" ];

          makeWrapperArgs =
            let
              tools = runtimeTools pkgs ++ lib.optionals withGrammar [ pkgs.jre ];
            in
            lib.optionals (tools != [ ]) [ "--prefix PATH : ${lib.makeBinPath tools}" ];

          meta = {
            description = "Find and fix text problems in EPUB files, review them in a terminal UI, export EPUB or KEPUB";
            mainProgram = "sift";
            platforms = systems;
          };
        };
    in
    {
      packages = forAllSystems (pkgs: rec {
        sift = mkSift pkgs { };
        sift-full = mkSift pkgs { withGrammar = true; };
        default = sift;
      });

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = lib.getExe self.packages.${pkgs.stdenv.hostPlatform.system}.default;
          meta.description = "Clean EPUB files in a terminal UI";
        };
      });

      # For NixOS or home-manager: nixpkgs.overlays = [ sift.overlays.default ];
      # Named sift-epub: nixpkgs already has a `sift` (a grep tool), which this must not replace.
      overlays.default = final: _prev: {
        sift-epub = mkSift final { };
        sift-epub-full = mkSift final { withGrammar = true; };
      };

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            ((pythonFor pkgs).withPackages (
              ps: deps ps ++ hunspellDeps ps ++ grammarDeps ps ++ devDeps ps ++ [ ps.setuptools ]
            ))
            pkgs.ruff
            pkgs.pip-audit # check Python dependencies for known CVEs
            pkgs.epubcheck # validate output: epubcheck book.fixed.epub
            pkgs.jre # for --grammar (LanguageTool)
            # Run the code in src/ directly, like an editable install.
            (pkgs.writeShellScriptBin "sift" ''exec python -m sift "$@"'')
          ]
          ++ runtimeTools pkgs;
          shellHook = ''
            export PYTHONPATH="$PWD/src''${PYTHONPATH:+:$PYTHONPATH}"
            echo "Sift dev shell: pytest, ruff check ., pip-audit, sift, epubcheck"
          '';
        };
      });

      checks = forAllSystems (pkgs: {
        package = self.packages.${pkgs.stdenv.hostPlatform.system}.default; # builds and runs the tests

        # Fails if nixpkgs (after security updates) has anything older than pyproject.toml's minimums.
        security-floors =
          let
            old =
              tooOld pkgs.python3Packages (floorsOf (pyproject.project.dependencies ++ extras.hunspell))
              ++ tooOld (pythonFor pkgs).pkgs (floorsOf extras.grammar);
          in
          assert lib.assertMsg (old == [ ])
            "Below Sift's minimum (security) versions: ${lib.concatStringsSep ", " old}. Add an entry to securityUpdates in flake.nix.";
          pkgs.runCommand "sift-security-floors" { } "touch $out";

        lint = pkgs.runCommand "sift-lint" { nativeBuildInputs = [ pkgs.ruff ]; } ''
          cd ${src}
          ruff check --no-cache .
          touch $out
        '';
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
