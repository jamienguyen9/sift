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
          ./assets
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
        ps.packaging # language-tool-python imports it, but nixpkgs doesn't list it
        ps.requests
        ps.urllib3
        ps.idna
        ps.certifi
        ps.tqdm
      ];
      devDeps = ps: [
        ps.pytest
        ps.pytest-asyncio
        ps.pytest-xdist
        ps.pytest-cov
        ps.pytest-randomly
        ps.mypy
      ];

      # Security fixes nixpkgs lacks yet; each switches itself off once nixpkgs catches up.
      # The check sits inside each value: making the names depend on versions recurses forever.
      securityUpdates = pkgs: _final: prev: {
        # GHSA-59qx-3jjv-x996, GHSA-27mw-m39x-fm32, GHSA-23p9-v872-36p9 (lxml parses every book)
        lxml =
          if lib.versionOlder prev.lxml.version "6.2.1" then
            prev.lxml.overridePythonAttrs (_old: rec {
              version = "6.2.1";
              src = pkgs.fetchFromGitHub {
                owner = "lxml";
                repo = "lxml";
                tag = "lxml-${version}";
                hash = "sha256-WTkqOvfIu9sGw0AfZp43/6K3Ww3ml4GN1SVElFF+WqY=";
              };
              # It asks for Cython 3.3.2; nixpkgs may have an older 3.3 (nixpkgs relaxes the pin too)
              postPatch = ''
                substituteInPlace pyproject.toml \
                  --replace-fail "Cython>=3.3.2 ; python_version >= '3.10'" "Cython>=3.3"
              '';
            })
          else
            prev.lxml;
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
        # CVE-2026-111497 (out-of-bounds write in the decoder; read when loading .woff2 fonts).
        # The Python package links nixpkgs' C library and takes its version from it: replace that.
        brotli =
          if lib.versionOlder prev.brotli.version "1.2.1" then
            prev.brotli.override {
              brotli = pkgs.brotli.overrideAttrs (_old: rec {
                version = "1.2.1";
                src = pkgs.fetchFromGitHub {
                  owner = "google";
                  repo = "brotli";
                  tag = "v${version}";
                  hash = "sha256-llY72cYffDv0ugsH0p89xIPEbElV4L8u7U/Fe8hT3gI=";
                };
              });
            }
          else
            prev.brotli;
        # Removed untrusted root certificates (used by the grammar extra)
        certifi =
          if lib.versionOlder prev.certifi.version "2026.10.18" then
            prev.certifi.overridePythonAttrs (_old: rec {
              version = "2026.10.23";
              src = pkgs.fetchFromGitHub {
                owner = "certifi";
                repo = "python-certifi";
                tag = version;
                hash = "sha256-uESJgC07To+bUePmwi180SCtAzAZkmEn1UolTWpB4X0=";
              };
            })
          else
            prev.certifi;
      };
      # Upstream tests that fail on CI in packages the updates above make us build
      rebuildFixes = _final: prev: {
        # Flaky on GitHub runners (failed #5 and #6)
        uvloop = prev.uvloop.overridePythonAttrs (old: {
          disabledTestPaths = (old.disabledTestPaths or [ ]) ++ [
            "tests/test_process.py::Test_UV_Process_Delayed::test_process_delayed_stdio__not_paused__no_stdin"
          ];
        });
      };
      pythonFor =
        pkgs:
        let
          python = pkgs.python3.override {
            self = python;
            packageOverrides = lib.composeExtensions (securityUpdates pkgs) rebuildFixes;
          };
        in
        python;

      # Minimum versions from pyproject.toml: "lxml>=6.2.1" -> { name = "lxml"; floor = "6.2.1"; }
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
          ps = (pythonFor pkgs).pkgs; # the set with security updates
        in
        ps.buildPythonApplication {
          pname = "sift";
          inherit version src;
          pyproject = true;

          build-system = [ ps.setuptools ];
          dependencies =
            deps ps ++ lib.optionals withHunspell (hunspellDeps ps) ++ lib.optionals withGrammar (grammarDeps ps);

          # The full test suite runs during the build (about 2 minutes).
          # kepubify too, so the tests marked needs_kepubify run against the real tool here.
          nativeCheckInputs = devDeps ps ++ [ ps.pytestCheckHook ] ++ runtimeTools pkgs;
          preCheck = ''
            # Tests write settings and saved scans; give them a writable home.
            export HOME=$(mktemp -d)
          '';
          pythonImportsCheck = [ "sift" ] ++ lib.optionals withGrammar [ "language_tool_python" ];

          # Launcher entry and icon, named sift-epub like the overlay (nixpkgs' grep tool is sift).
          # Exec gets the full path, so the launcher never starts that other sift.
          postInstall = ''
            install -Dm644 assets/sift.svg $out/share/icons/hicolor/scalable/apps/sift-epub.svg
            for size in 16 32 48 192 512; do
              install -Dm644 assets/sift-$size.png $out/share/icons/hicolor/''${size}x''${size}/apps/sift-epub.png
            done
            install -Dm644 assets/sift-epub.desktop $out/share/applications/sift-epub.desktop
            substituteInPlace $out/share/applications/sift-epub.desktop --replace-fail "Exec=sift" "Exec=$out/bin/sift"
          '';

          makeWrapperArgs =
            let
              tools = runtimeTools pkgs ++ lib.optionals withGrammar [ pkgs.jre_headless ]; # LanguageTool draws nothing
            in
            lib.optionals (tools != [ ]) [
              "--prefix"
              "PATH"
              ":"
              (lib.makeBinPath tools)
            ];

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
            # Check Python dependencies for known CVEs. Wrapped: it runs `python -m pip`, and listed
            # directly its whole dependency tree would land on PYTHONPATH (see shellHook).
            (pkgs.writeShellScriptBin "pip-audit" ''
              PYTHONPATH=${pkgs.python3Packages.pip}/${pkgs.python3.sitePackages} exec ${lib.getExe pkgs.pip-audit} "$@"
            '')
            pkgs.epubcheck # validate output: epubcheck book.fixed.epub
            pkgs.jre_headless # for --grammar (LanguageTool)
            # Run the code in src/ directly, like an editable install.
            (pkgs.writeShellScriptBin "sift" ''exec python -m sift "$@"'')
          ]
          ++ runtimeTools pkgs;
          shellHook = ''
            # src only: Nix's setup hooks list every store package here, which shadows a uv .venv's newer
            # copies (platformdirs 4.11 imported, 4.14's pytest plugin registered: pytest won't start).
            export PYTHONPATH="$PWD/src"
            echo "Sift dev shell: pytest, ruff check ., pip-audit, sift, epubcheck"
          '';
        };
      });

      checks = forAllSystems (pkgs: {
        package = self.packages.${pkgs.stdenv.hostPlatform.system}.default; # builds and runs the tests
        package-full = self.packages.${pkgs.stdenv.hostPlatform.system}.sift-full; # and that --grammar can load

        # Fails if nixpkgs (after security updates) has anything older than pyproject.toml's minimums.
        security-floors =
          let
            old =
              tooOld (pythonFor pkgs).pkgs (floorsOf (pyproject.project.dependencies ++ extras.hunspell ++ extras.grammar));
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
