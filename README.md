<!-- banner:start -->
<p align="center"><img src="docs/images/banner.png" alt="rtl-link" width="100%"></p>
<!-- banner:end -->

# rtl-link

`rtl-link` is a zero-dependency Python CLI that acts as a static linker for multi-file Verilog/SoC designs. It scans directories and `.f` filelists, safely evaluates `#(.PARAM(...))` and `$clog2(...)` port-width expressions, catches cross-module integration bugs, renders hierarchy graphs, and auto-stitches Verilog-2001 top-level wrappers.

## At a glance

![rtl-link terminal demo](docs/images/demo.gif)

### Quick start

```sh
git clone https://github.com/Ian684/rtl-link.git
cd rtl-link

# 1. Audit a multi-file parameterized SoC directory (exit 0 when clean)
python -m rtl_link audit examples/clean_soc --strict

# 2. Catch width mismatches, multi-drivers, missing ports & blackboxes
python -m rtl_link audit examples/clean_soc/alu_core.v examples/clean_soc/uart_csr.v \
    examples/broken_soc/broken_top.v --top broken_top --strict

# 3. Export resolved hierarchy as ASCII tree, Mermaid, or Graphviz DOT
python -m rtl_link tree examples/clean_soc --format mermaid

# 4. Auto-stitch child modules into a Verilog-2001 top wrapper
python -m rtl_link stitch examples/clean_soc/alu_core.v examples/clean_soc/uart_csr.v \
    --top-name soc_wrapper -o soc_wrapper.v
```

## Features

- **Parameterized Expression & Width Engine**
  - Evaluates `#(.DATA_W(32), .DEPTH(16))` overrides, `localparam`s, arithmetic/bitwise ops, and `$clog2(...)`.
  - Computes parent connection widths for signals, slices (`bus[15:8]`), concatenations (`{4'h0, page}`), replications (`{4{en}}`), and sized literals (`12'h000`).
- **Cross-Module Linker Checks (`audit`)**
  - `LINK_WIDTH_MISMATCH`: detects silent truncation/zero-extension across module boundaries
  - `LINK_UNKNOWN_PORT` / `LINK_UNCONNECTED_INPUT`: catches misspelled `.port(...)` or missing required inputs
  - `LINK_CONST_TO_OUTPUT`: prevents tying constant literals to `output`/`inout` ports
  - `LINK_MULTI_DRIVER`: detects nets driven by multiple `output` ports or `assign` statements
  - `LINK_UNKNOWN_MODULE` / `LINK_CYCLE`: flags missing modules (`--allow-blackbox` supported) and cyclic instantiations
- **Hierarchy & Auto-Stitching (`tree`, `stitch`)**
  - Exports `text`, `mermaid` (`flowchart TD`), `dot`, `md`, or `json`.
  - `stitch` matches `output` -> `input` port names, declares internal `wire`s, and exposes unmatched ports cleanly.

## Development

Requires Python 3.10 or later; the implementation uses only the Python standard library.

```sh
python -m unittest discover -s tests -v
python -m compileall -q rtl_link tests
```

## License

Copyright © 2026 Ian684. Licensed under the MIT License; see [LICENSE](LICENSE).
