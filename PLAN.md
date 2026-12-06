# `rtl-link` 開發規劃書

> **定位**：零外部依賴的多檔案 Verilog RTL 階層連結檢查器、參數化位寬驗證器、架構圖產生器與 Top Wrapper 自動縫合工具（Python 3.10+）。

## 1. 為什麼更進階且實用？

單檔 RTL Linter 看不到「**模組與模組之間的接線錯誤**」。大型 FPGA / SoC 專案（例如 `fault-v` 或包含多顆 IP 的頂層設計）最常出現的隱蔽問題都發生在跨模組整合層：
- 子模組改了 `parameter` 位寬（如 `#(.ADDR_WIDTH(16))`），上層接線卻還是舊寬度，Verilog 會靜默截斷 MSB 或補零！
- `.port_name(...)` 拼錯、漏接關鍵 `input`、把常數 `1'b0` 接到 `output`、或是同一條 `wire` 被兩個子模組的 `output` 重複驅動（Multi-driver）。
- 接手專案時想快速看懂整顆 SoC 的模組階層相依性（Hierarchy Tree / Mermaid）或快速把幾個 IP 縫成 Top Wrapper。

`rtl-link` 用純 Python 標準函式庫實作安全常數運算式求值（含 `$clog2`）與跨模組符號連結器，把軟體編譯器的「Linker」概念完整搬進 Verilog 前端開發。

---

## 2. 核心功能

### 2.1 多檔案解析與參數化位寬求值（`parser.py` + `expr.py`）
- 遞迴掃描目錄、指定 `.v` 檔或 `-f filelist.f`
- 支援 ANSI 與傳統 non-ANSI Verilog-2001 模組埠宣告、`parameter` / `localparam` 預設值、`#(.PARAM(EXPR))` 實例覆寫
- 內建安全 AST 常數求值器：支援四則/位元運算、`?:` 與 `$clog2(...)`，精確算出每個實例展開後的位寬
- 支援父層接線表示式寬度解析：純訊號、`sig[msb:lsb]`、`sig[bit]`、串接 `{a, b}`、重複 `{N{sig}}` 與定寬常數 `8'hFF`

### 2.2 跨模組連結審計（`linker.py`）
- `LINK_UNKNOWN_MODULE`：實例化了未定義的模組（支援 `--allow-blackbox`）
- `LINK_CYCLE`：偵測模組循環實例化
- `LINK_UNKNOWN_PORT`：具名連接 `.foo(...)` 引用了子模組不存在的埠
- `LINK_UNCONNECTED_INPUT`：子模組 `input` 埠未接線
- `LINK_WIDTH_MISMATCH`：父層連線與子模組展開後埠寬不一致（顯示雙方實際 bit 數）
- `LINK_CONST_TO_OUTPUT`：將常數接到 `output` / `inout` 埠
- `LINK_MULTI_DRIVER`：多顆子模組 `output`（或 `output` 與 `assign`）重複驅動同一條 `wire`

### 2.3 階層視覺化與自動縫合（`tree` / `graph` / `stitch`）
- `audit <paths...> [--top <mod>] [--format text|json|md] [--strict]`
- `tree <paths...> [--top <mod>] [--format text|mermaid|dot|json]`
- `stitch <files...> --top-name soc_top -o soc_top.v`：自動比對同名連接埠產生內部 `wire`、縫合所有實例並輸出完整 Verilog-2001 Top Wrapper
