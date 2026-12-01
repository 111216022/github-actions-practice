# github-actions-practice
Practice project for learning GitHub Actions

AES 對稱加密測資、validator 的 `--testcases` 用法與 ECDSA 結果簽章，請看 [加密測資說明](docs/encrypted-testcases.md)。

## 逐行註解閱讀方式

專案的 Python、C++、GitHub Actions 設定及 `.gitignore` 已加入繁體中文註解。
Python 的 `#`、C++ 的 `//` 後面是說明，不會作為程式執行；Python 的三引號文字是文件字串。
註解放在程式上一行時，說明緊接著的那一行；放在行尾時，說明同一行。
空白行用來分隔段落；Python 的縮排則決定函式、迴圈與條件判斷的範圍，不可任意刪除。
Markdown 的 `#` 是標題、三個反引號包住的是程式區塊，文件本身不會自動執行指令。

建議依序閱讀 [hello.py](hello.py)、[validator.cpp](validator.cpp)，
再閱讀 [CLI 測試](tests/test_validator_cli.py)、
[GitHub Actions](.github/workflows/hello.yml) 與 [C++ 範例](examples/sum.cpp)。
所有 `.txt` 都是純資料；各檔案每一行的內容與用途整理在 [測資逐行說明](docs/test-data-lines.md)。

## Validator：CLI 單筆測資驗證工具

從輸入測資檔案讀取內容，固定執行專案內的 `hello.py`，再與預期輸出檔案自動比對。
結果直接顯示在終端機，不需要 GUI 或互動操作。
需要支援 C++17 的編譯器，以及 Python 3.9 以上（用來執行受測的 hello.py）。
編譯還需要 OpenSSL 3 的開發套件與 nlohmann/json 標頭；解密與 JSON 解析直接在 C++ 中完成。
在 MSYS2 UCRT64 終端機安裝：`pacman -S --needed mingw-w64-ucrt-x86_64-openssl mingw-w64-ucrt-x86_64-nlohmann-json`。

Windows 的 VS Code 已設定使用 `C:\msys64\ucrt64\bin\g++.exe`。
先開啟要編譯的 `validator.cpp` 或 `examples/sum.cpp`，再按 **Ctrl+Shift+B**，即可在原始碼旁產生同名 `.exe`。
建置工作會設定編譯所需的 PATH，使用 C++17 並靜態連結編譯器執行階段，產生的程式可直接執行。

先在專案根目錄編譯，將執行檔放在 hello.py 旁邊：

```powershell
# 將新版編譯器加入目前終端機的 PATH。
$env:PATH = "C:\msys64\ucrt64\bin;" + $env:PATH
g++ -std=c++17 -O2 -Wall -Wextra -pedantic -static validator.cpp -o validator.exe -lcrypto -lws2_32 -lgdi32 -lcrypt32
# 編譯及執行兩數相加的 C++ 範例。
g++ -std=c++17 -O2 -Wall -Wextra -pedantic -static examples/sum.cpp -o examples/sum.exe
"2 3" | .\examples\sum.exe
```

Linux 先安裝 `libssl-dev` 與 `nlohmann-json3-dev`，再使用 `g++ -std=c++17 -O2 -Wall -Wextra validator.cpp -o validator -lcrypto`，下列指令的 `.\validator.exe` 改成 `./validator`。
MSVC 需另備相容的 OpenSSL 與 JSON 開發套件、設定 include/lib 路徑並連結 libcrypto；目前驗證的 Windows 建置環境是 MSYS2 UCRT64。

### 使用方式

使用者將解答寫在 [hello.py](hello.py)，從標準輸入讀取測資，只印出答案。
目前提供兩數相加的範例，使用 `sys.stdin.read().split()`，支援空格或分行輸入。

在專案資料夾執行，指定輸入測資與正確答案檔案：

```powershell
# 執行驗證工具；--input 指定輸入檔，--expected 指定答案檔；這兩個檔案需先自行準備。
.\validator.exe --input ".\input.txt" --expected ".\output.txt"
```

- `--input`：輸入測資檔案，內容會自動傳給程式的標準輸入（stdin）。
- `--expected`：輸出測資檔案，也就是正確答案，用來比對程式的標準輸出（stdout）。
- `--timeout`：選填，執行時間上限，單位為秒，預設為 5。

路徑相對於下指令時所在的資料夾，也可以使用絕對路徑；路徑含空格時請加引號。
每次執行都會重新讀取檔案，不需要將測資貼進程式碼。
驗證目標固定為 validator 執行檔同一個資料夾的 `hello.py`。
Windows 預設使用 PATH 中的 `python`，Linux 使用 `python3`；可用 `--python` 指定 Python 執行檔路徑。

例如使用專案內的加法測資：

```powershell
# 使用 examples 內附的測資與答案，並把解答程式的時間上限設成 3 秒。
.\validator.exe --input ".\examples\input.txt" --expected ".\examples\expected.txt" --timeout 3
```

[examples/input.txt](examples/input.txt) 內容為 `2 3`；
[examples/expected.txt](examples/expected.txt) 的正確答案為 `5`。
專案中的 `hello.py` 已提供對應解答，可以直接執行上面的指令。

### 已附測資

[testcases/testcases.json](testcases/testcases.json) 提供 **12 組兩數相加測資**，每筆包含 `id`、`input` 與 `expected`。
涵蓋正數、零、負數、正負混合、相消、大數、32 位元整數邊界、分行與空白格式。

```powershell
# 先依加密測資說明產生 AES key 與密文，再逐筆驗證全部測資。
.\validator.exe --testcases testcases/testcases.enc.json --secret-key keys/secret_key.hex --python python
```

請直接修改 JSON 維護測資；原本 01～12 的 24 個文字檔已移除。修改後依[加密測資說明](docs/encrypted-testcases.md)重新產生密文。
這些測資適用於 `hello.py` 範例的兩數相加規格；其他題目需要對應的題目規格與答案。

### GitHub Actions 自動驗證

[hello.yml](.github/workflows/hello.yml) 會在每次 push 時自動觸發，不限分支。
第一次請將 Workflow、`hello.py`、`validator.cpp`、`testcase_crypto.hpp`、`scripts`、`requirements.txt`、`tests`、`keys/public_key.pem` 與 `testcases/testcases.json` 一併提交並推送到 GitHub。
之後學生只要修改 `hello.py`、commit 並 push，就不需要在本機開終端機執行 validator。

```text
學生修改 hello.py → git push → Workflow 自動觸發 → validator 逐筆驗證
                                                   ├─ 全部 PASS → 綠勾
                                                   └─ 任一 FAIL → 紅叉
```

Workflow 會編譯 C++17 Validator、準備 Python 3.12 並執行整合測試，再從 `testcases/testcases.json` 產生當次使用的 AES key 與密文，交給 validator 驗證。
目前共 12 組；日後直接在 JSON 新增測資並推送，即會自動納入驗證。CI 不需要本機私密金鑰。
每組解答最多執行 5 秒，失敗後仍會繼續驗證其餘測資。
答案錯誤、程式異常、逾時、JSON 格式錯誤或完全沒有測資，都會讓驗證步驟失敗。

推送後，到 GitHub 儲存庫的 **Actions → Validate hello.py → 該次執行 → run-python → Run validator**，
執行紀錄中可查看各筆測資的 PASS／FAIL；失敗時會顯示原因及相關輸出。
GitHub 依步驟的結束代碼判定成功或失敗（[官方說明](https://docs.github.com/en/actions/how-tos/create-and-publish-actions/set-exit-codes)）。

### 參數說明

查看完整參數：

```powershell
# 顯示可用參數與預設值，顯示完就結束，不會執行 hello.py。
.\validator.exe --help
```

### CLI 結果

通過時的輸出範例（耗時依實際執行而定）：

```text
PASS：通過：實際輸出與預期輸出相符。
耗時：0.025 秒｜程式結束代碼：0
--- 實際輸出（stdout） ---
5
```

上述四行依序表示：驗證是否通過與原因、耗時及解答結束代碼、實際輸出區塊的標題、解答印出的答案。

答案不同時會顯示 `FAIL`、第一個不同的行號、實際輸出與預期輸出。
程式異常結束或逾時也會顯示 `FAIL`；有標準錯誤（stderr）時一併列出。

| Validator 結束代碼 | 意義 |
| --- | --- |
| 0 | 答案相符，且程式正常結束 |
| 1 | 答案不符、執行失敗、逾時或程式輸出編碼無效 |
| 2 | 參數錯誤、指定檔案不存在，或測資無法讀取 |

PowerShell 可使用 `$LASTEXITCODE` 取得結束代碼。
自動化腳本或 GitHub Actions 也可以根據非 0 結束代碼判定失敗。

### 執行方式與比對規則

- 一次驗證一組輸入與預期輸出檔案，`hello.py` 可用 `input()` 或 `sys.stdin` 讀取資料，以 `print()` 輸出答案。
- 測資檔案須為 UTF-8，接受含 BOM 的檔案；讀取時移除檔案開頭的 BOM。
- 輸入保留原有換行與空白，以 UTF-8 傳入；不自動補換行，送完後關閉標準輸入，程式可以讀到 EOF。
- `hello.py` 以獨立的 Python 行程執行，啟用 UTF-8 模式，工作目錄為它所在的專案資料夾。
- 逾時會停止啟動的程式，並顯示已擷取的輸出。
- 程式輸出須為 UTF-8，編碼無效時不會判定通過。
- 比對時統一 Windows／Linux 換行格式，忽略最後一個換行；其餘空格、Tab、多餘空白行皆須相符。
- stderr 另外列出，不參與答案比對。程式結束代碼非 0 時視為執行失敗。

本版直接在本機執行程式，沒有沙箱隔離；請執行你信任的程式碼。
目前不支援要求程式自行開啟指定檔案的輸入／輸出方式、互動式對話、批次測資或子行程管理。

### 程式結構與測試

- `hello.py`：使用者撰寫的解答，目前為兩數相加範例。
- `validator.cpp`：CLI 參數、測資檔案讀取、子程序執行、逾時控制、答案比對與結果顯示。
- `tests/test_validator_cli.py`：透過 CLI 實際執行程式的整合測試。

先編譯 Validator，再執行測試：

```powershell
# -m 執行 unittest 模組；discover 自動尋找測試；-s tests 指定資料夾；-v 顯示每個測試的詳細結果。
python -m unittest discover -s tests -v
```
