# github-actions-practice
Practice project for learning GitHub Actions

AES 對稱加密測資、validator 的預設測資與 ECDSA 結果簽章，請看 [加密測資說明](docs/encrypted-testcases.md)。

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

## Validator：加密測資驗證工具

從執行檔旁的 `testcases.json.enc` 讀取全部測資，逐筆執行同目錄的 `hello.py`，再與預期輸出自動比對。全部通過後，自動產生同目錄的 `certificate.json`。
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

將 `testcases.json.enc` 放在 `validator.exe` 與 `hello.py` 同一個資料夾，直接執行即可驗證全部測資：

```powershell
.\validator.exe
```

validator 不接受命令列參數；傳入任何參數都會以代碼 2 結束。測資、解答與憑證路徑固定以執行檔所在目錄為準，即使從其他工作目錄啟動也一樣。

每次執行都會重新讀取測資，每筆測資固定限時 5 秒。Windows 使用 PATH 中的 `python`，Linux 使用 `python3`；請先確認對應指令可執行。

解密與簽章固定使用內嵌金鑰。每次不帶參數執行時，先刪除執行檔旁的舊 `certificate.json`，只有整批測資全部通過才重新產生憑證。答案錯誤、程式異常、逾時、必要檔案遺失或測資驗證失敗，都不保留舊憑證；寫入失敗也會清除不完整檔案。無法刪除時會明確回報錯誤並以代碼 2 結束。傳入參數會直接拒絕執行，不變更憑證。

測資使用 AES-256-GCM 驗證完整性，解密後再核對 validator 內嵌的可信明文 SHA-256。全部測資通過且簽章前 `tests_sha256` 再次核對相符，才產生 ECDSA 簽章憑證。即使使用正確 AES key 重新加密被修改的測資，原本的 validator 仍會拒絕。驗證流程與內嵌金鑰的限制見[測資防竄改說明](docs/encrypted-testcases.md#測資防竄改的驗證方式)。

### 已附測資

[testcases/testcases.json](testcases/testcases.json) 提供 **12 組兩數相加測資**，每筆包含 `id`、`input` 與 `expected`。
涵蓋正數、零、負數、正負混合、相消、大數、32 位元整數邊界、分行與空白格式。

```powershell
# 先依加密測資說明將密文產生在執行檔旁，再逐筆驗證全部測資。
.\validator.exe
```

請直接修改 JSON 維護測資；原本 01～12 的 24 個文字檔已移除。正式更新時依[加密測資說明](docs/encrypted-testcases.md#正式更新可信測資)，以 `--pin-tests-sha256` 重新加密並更新原始碼中的可信雜湊，再重新編譯 validator。一般加密與 CI 不會自動更新可信雜湊。
這些測資適用於 `hello.py` 範例的兩數相加規格；其他題目需要對應的題目規格與答案。

### GitHub Actions 自動驗證

[hello.yml](.github/workflows/hello.yml) 會在每次 push 時自動觸發，不限分支。
第一次請將 Workflow、`.gitattributes`、`hello.py`、`validator.cpp`、`testcase_crypto.hpp`、`scripts`、`requirements.txt`、`tests`、`keys/public_key.pem`、`testcases/testcases.json` 與 `testcases.json.enc` 一併提交並推送到 GitHub。
之後學生只要修改 `hello.py`、commit 並 push，就不需要在本機開終端機執行 validator。

```text
學生修改 hello.py → git push → Workflow 自動觸發 → validator 逐筆驗證
                                                   ├─ 全部 PASS → 綠勾
                                                   └─ 任一 FAIL → 紅叉
```

Workflow 會編譯 C++17 Validator、準備 Python 3.12 並執行整合測試，再用內嵌 AES key 將 `testcases/testcases.json` 加密為根目錄的 `testcases.json.enc`，直接執行 validator 驗證並在全部通過後產生憑證。
目前共 12 組；日後在 JSON 新增測資後，須先執行上述可信測資更新流程，再一併推送測資、密文及內嵌雜湊變更。CI 不需要本機私密金鑰，也不會自行核准新測資。
每組解答最多執行 5 秒，失敗後仍會繼續驗證其餘測資。
答案錯誤、程式異常、逾時、JSON 格式錯誤或完全沒有測資，都會讓驗證步驟失敗。

推送後，到 GitHub 儲存庫的 **Actions → Validate hello.py → 該次執行 → run-python → Run validator**，
執行紀錄中可查看各筆測資的 PASS／FAIL；失敗時會顯示原因及相關輸出。
GitHub 依步驟的結束代碼判定成功或失敗（[官方說明](https://docs.github.com/en/actions/how-tos/create-and-publish-actions/set-exit-codes)）。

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
| 0 | 全部答案相符，且憑證成功產生 |
| 1 | 答案不符、執行失敗、逾時或程式輸出編碼無效 |
| 2 | 傳入參數、必要檔案不存在、測資無法讀取，或憑證產生失敗 |

PowerShell 可使用 `$LASTEXITCODE` 取得結束代碼。
自動化腳本或 GitHub Actions 也可以根據非 0 結束代碼判定失敗。

### 執行方式與比對規則

- 逐筆驗證加密檔內的輸入與預期輸出，`hello.py` 可用 `input()` 或 `sys.stdin` 讀取資料，以 `print()` 輸出答案。
- 加密前的測資 JSON 須為 UTF-8，接受含 BOM 的 JSON。
- 輸入保留原有換行與空白，以 UTF-8 傳入；不自動補換行，送完後關閉標準輸入，程式可以讀到 EOF。
- `hello.py` 以獨立的 Python 行程執行，啟用 UTF-8 模式，工作目錄為它所在的專案資料夾。
- 逾時會停止啟動的程式，並顯示已擷取的輸出。
- 程式輸出須為 UTF-8，編碼無效時不會判定通過。
- 比對時統一 Windows／Linux 換行格式，忽略最後一個換行；其餘空格、Tab、多餘空白行皆須相符。
- stderr 另外列出，不參與答案比對。程式結束代碼非 0 時視為執行失敗。

本版直接在本機執行程式，沒有沙箱隔離；請執行你信任的程式碼。
目前不支援要求程式自行開啟指定檔案的輸入／輸出方式、互動式對話或子行程管理。

### 程式結構與測試

- `hello.py`：使用者撰寫的解答，目前為兩數相加範例。
- `validator.cpp`：固定路徑的測資解密、子程序執行、逾時控制、答案比對與憑證簽章。
- `tests/test_validator_cli.py`：透過 CLI 實際執行程式的整合測試。
- `tests/test_trusted_testcases.py`：使用正式編譯的 validator，測試已知 AES key 後替換測資仍被拒絕，以及可信雜湊更新流程。

CLI 與解析器測試會另行編譯綁定特定測試資料的暫存 validator，依測資快取重用，需要 `g++`（或設定 `CXX` 為編譯器路徑）。不修改正式執行檔，也沒有加入執行時跳過雜湊檢查的選項。

先編譯 Validator，再執行測試：

```powershell
# -m 執行 unittest 模組；discover 自動尋找測試；-s tests 指定資料夾；-v 顯示每個測試的詳細結果。
python -m unittest discover -s tests -v
```
