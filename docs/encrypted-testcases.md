# AES 測資加密與 ECDSA 結果簽章

測資使用 AES-256-GCM；Python 加密工具和 validator 使用同一把 32-byte secret key。ECDSA P-256 / SHA-256 用來簽署結果，不用來加密測資。AES key 與 ECDSA 公私鑰是獨立的。

## 安裝與編譯

Python 工具需要 `python -m pip install -r requirements.txt`。
Windows MSYS2 UCRT64 安裝 `pacman -S --needed mingw-w64-ucrt-x86_64-openssl mingw-w64-ucrt-x86_64-nlohmann-json`。

```powershell
$env:PATH = "C:\msys64\ucrt64\bin;" + $env:PATH
g++ -std=c++17 -O2 -Wall -Wextra -pedantic -static validator.cpp -o validator.exe -lcrypto -lws2_32 -lgdi32 -lcrypt32
```

Linux 安裝 `libssl-dev nlohmann-json3-dev`，再以 `g++ -std=c++17 -O2 -Wall -Wextra -pedantic validator.cpp -o validator -lcrypto` 編譯；執行時改用 `./validator`。

## 完整流程

使用現有的 `testcases/testcases.json` 作為測資來源，將加密結果 `testcases.json.enc` 放在專案根目錄，與 validator 執行檔及 `hello.py` 放在一起。

直接執行 `.\validator.exe` 會讀取執行檔旁的 `testcases.json.enc` 並執行同目錄的 `hello.py`，不受啟動時工作目錄影響。validator 不接受任何命令列參數；必要檔案不存在或傳入參數時會回報錯誤並以代碼 2 結束。每筆測資固定限時 5 秒；Windows 使用 PATH 中的 `python`，Linux 使用 `python3`。

```powershell
python scripts/crypto_testcases.py encrypt --input testcases/testcases.json --output testcases.json.enc --validator-source validator.cpp
.\validator.exe
python scripts/crypto_testcases.py verify --input certificate.json --public-key keys/public_key.pem
```

固定使用 validator 內既有的示範 ECDSA 私鑰簽章，對應公鑰為 `keys/public_key.pem`。AES secret key 也內嵌在 validator.cpp，編譯後存在 validator.exe 裡，不讀取外部 key 檔案。每次不帶參數執行時，先刪除執行檔旁的舊 `certificate.json`，只有整批測資全部通過才重新產生憑證。答案錯誤、執行異常、逾時、必要檔案遺失或測資驗證失敗，都不保留舊憑證；寫入失敗也會清除不完整檔案。無法刪除時明確回報錯誤並以代碼 2 結束。傳入參數會直接拒絕執行，不變更憑證。

Python 加密、解密與驗章工具仍使用各自的參數；移除參數功能的範圍僅限 validator。

### 正式更新可信測資

一般加密指令只接受與 `validator.cpp` 內 `TRUSTED_TESTS_SHA256` 相同的明文，不會自動改變可信雜湊。確定要採用新測資時，先修改 `testcases/testcases.json`，再明確指定 `--pin-tests-sha256`：

```powershell
python scripts/crypto_testcases.py encrypt --input testcases/testcases.json --output testcases.json.enc --validator-source validator.cpp --pin-tests-sha256
$env:PATH = "C:\msys64\ucrt64\bin;" + $env:PATH
g++ -std=c++17 -O2 -Wall -Wextra -pedantic -static validator.cpp -o validator.exe -lcrypto -lws2_32 -lgdi32 -lcrypt32
.\validator.exe
```

工具只讀取一次明文，以同一份 bytes 加密並計算 SHA-256；密文成功寫入後，才更新原始碼中的可信雜湊。它不會重新編譯執行檔，必須完成上述編譯步驟，再一起發布新的 validator 與密文。若寫檔中途失敗，須修正問題後重跑指令；不同版本的密文與 validator 不會因而被接受。

提交時一併檢查測資、密文及 `validator.cpp` 的雜湊變更。GitHub Actions 使用一般加密指令，**不使用 `--pin-tests-sha256`**，因此單獨更改測資不會自動取得信任。使用 `--secret-key` 的獨立加密仍可處理任意合法測資，但不能更新 validator 的可信雜湊。

雜湊涵蓋原始 bytes，包括空白、換行與 BOM；`.gitattributes` 固定這份測資 JSON 以 LF checkout，避免 Windows 與 Linux 的自動換行轉換造成不符。編輯器若重新縮排或改成 CRLF，也需要經過明確的測資更新流程。

手動解密：

```powershell
python scripts/crypto_testcases.py decrypt --input testcases.json.enc --output testcases/decrypted.json --validator-source validator.cpp
```

## 測資防竄改的驗證方式

`testcases.json.enc` 使用 **AES-256-GCM**，格式為標頭 `TESTCASES-ENC-v2`（含結尾 NUL）、12-byte nonce、密文及 16-byte authentication tag。標頭與 nonce 也作為 AAD 納入驗證。C++ 解密時以 `EVP_DecryptFinal_ex` 檢查 tag；格式錯誤或驗證失敗即停止，不解析 JSON、不執行 hello.py，也不保留舊憑證。

AES-GCM 能偵測密文、nonce、tag 或標頭被修改，但持有同一 AES key 的人仍能產生有效的新密文（見 [cryptography 的 AESGCM 說明](https://cryptography.io/en/46.0.0/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM)）。因此 validator 另外內嵌一份固定可信的明文 SHA-256：

1. AES-GCM 解密成功後，對記憶體中那份明文原始 bytes 計算 SHA-256，與編譯時固定的 `TRUSTED_TESTS_SHA256` 比對。不符即回傳 2，不解析測資、不執行 `hello.py`，並清除舊憑證。
2. 解析並逐筆執行同一份已驗證的明文測資；雜湊不從執行後的外部檔案重算。
3. 全部測資通過後，組成憑證 payload，再將準備簽署的 `payload.tests_sha256` 與內嵌值核對。相同才載入私鑰、簽章及寫入憑證；不符回傳 2 並清除憑證。

因此，即使明文與密文一起被替換，且攻擊者知道 AES key、重新產生有效 GCM tag，原本的 validator 仍會拒絕。相同明文使用新的 nonce 重新加密則可以通過。執行時不讀取明文 JSON、原始碼或外部雜湊檔，也不接受參數或環境變數覆寫可信值。

這層保護以 **validator 執行檔及其建置來源可信** 為前提。能修改原始碼重新編譯或修改執行檔的人，也能替換可信雜湊或移除檢查；單純把雜湊藏在程式裡無法解決這個問題。CI 若接受未審核的 validator、工作流程或可信雜湊變更，也不構成獨立的安全邊界。

憑證的 `tests_sha256` 是明文測資原始 bytes 的 SHA-256，與其餘 payload 一起接受 ECDSA 簽章。下方的 `verify --testcases` 可將憑證與另一份可信的原始測資核對；只執行 `verify` 而未指定測資，僅會驗章，不會核對測資。ECDSA 私鑰同樣內嵌，這仍是示範用途，不能視為防止持有私鑰者偽造的保證。

## v4 摘要憑證

新憑證使用 `validator-certificate-v4`，外層只有 `payload` 與 `signature`。payload 是物件，依以下順序以兩個空格縮排：

| 欄位 | 定義 |
| --- | --- |
| `algorithm` | `ECDSA-P256-SHA256`：P-256、SHA-256、DER 簽章以十六進位存放 |
| `format` | `validator-certificate-v4` |
| `passed` | 通過筆數，整數 |
| `runtime_ns` | 整次評測迴圈的經過時間，整數奈秒 |
| `source_code` | 實際受測的完整 UTF-8 hello.py 內容 |
| `source_file` | 受測檔名，例如 hello.py |
| `tests_sha256` | 實際解密並解析的明文測資 JSON 原始 bytes 的 SHA-256 |
| `total` | 總測資筆數，整數 |

不再包含 results、passed_count、逐筆時間或其他重複欄位。逐筆判分、終端輸出維持不變。全部通過且測資雜湊相符才讀取私鑰並簽章；有任何測試失敗回傳 1 且不產生憑證；設定、解密、測資雜湊不符或輸出錯誤回傳 2。新版驗章後的整體 PASS 由 `passed == total` 判斷，不以 passed 是否非零判斷。驗章工具回傳 0 表示驗證成功，結果 PASS／FAIL 另行顯示。

`runtime_ns` 使用 steady_clock 從第一筆測試前計時到最後一筆判分與終端輸出完成，包括 Python 啟動、程式執行、判分及輸出，不包含前置解密、載入或後續簽章；奈秒是記錄單位，不代表時鐘有奈秒精度。

指定憑證輸出時，每筆測試先核對原始碼 SHA-256，再執行同一份已讀取的 bytes；簽章前再檢查檔案未變動。此綁定只涵蓋 hello.py，不涵蓋匯入的其他檔案。內嵌私鑰是示範用途，此專案未隔離不可信程式。

## 驗章與明文測資核對

```powershell
python scripts/crypto_testcases.py verify --input certificate.json --public-key keys/public_key.pem --testcases testcases/testcases.json
```

先驗章，再讀取指定的原始明文 JSON 計算 SHA-256。v4 不對密文計算雜湊，所以相同明文重新加密不影響核對。明文的空白、換行、BOM 都保留並納入雜湊；即使 JSON 意義相同，重新縮排測資檔也會造成不符。這與憑證 payload 的正規化是兩件事。

未提供測資時只驗章，顯示 `Testcases not checked`。不符時回傳 2 並顯示 `SHA-256 mismatch`。憑證縮排不影響驗章，修改 passed 或任何 payload 內容會驗章失敗。

舊版單筆明文模式產生的憑證仍可用 Python 驗章工具的 `--test-input input.txt --test-expected expected.txt` 驗證；目前 validator 僅讀取固定的加密測資檔。

v1／v2 字串 payload 仍使用原始字串 bytes 驗章；v3 物件 payload 仍依原正規化規則驗章，保留布林 passed 語意。舊 v2／v3 的 tests_hash_scope 為 encrypted-file-v1 時，仍須提供當初的密文；不會套用 v4 的明文規則。沒有 tests_sha256 的舊憑證只能驗章。

憑證固定輸出在 validator 執行檔旁的 `certificate.json`，全部通過後會覆寫同名檔案。GitHub Actions 也直接執行 validator，在全部通過後產生憑證。

## v3／v4 共用 JSON 正規化規則

`payload.format` 為 `validator-certificate-v3` 或 `validator-certificate-v4`，指定使用本專案的 **canonical JSON v1** 規則（不是 RFC 8785）。C++ `canonical_json` 與 Python 同名函式實作以下規則；只正規化 payload，外層 signature 不在簽章範圍內。

1. 物件鍵依 Unicode scalar value 順序排序（有效 UTF-8 的位元組字典序與此相同）；遞迴處理所有物件。拒絕重複鍵。陣列維持原順序。
2. 不加入縮排、空白或末尾換行；以 `,` 和 `:` 分隔。null、布林分別寫成 `null`、`true`、`false`。
3. 字串加雙引號，雙引號和反斜線跳脫。控制字元使用 JSON 的 `\b`、`\t`、`\n`、`\f`、`\r`，其餘 U+0000–001F 使用小寫 `\u00xx`；U+007F 及所有非 ASCII 字元也使用小寫 `\uXXXX`，非 BMP 使用 UTF-16 surrogate pair。斜線 `/` 不跳脫。不做 Unicode NFC/NFD 正規化，拒絕孤立 surrogate。
4. 數字（不含布林）轉為 IEEE-754 binary64。整數限定在 ±9007199254740991 內，拒絕非有限值。正負零都輸出 `0`；其餘數字以科學記號輸出，小數點後固定 16 位（17 位有效數字，round-to-nearest/ties-to-even），指數以小寫 `e` 連接十進位整數，省略正號與前導零。例如 1 與 1.0 都是 `1.0000000000000000e0`，0.125 是 `1.2500000000000000e-1`。C++ 使用 classic locale，避免小數點受系統語系影響。
5. 將上述結果編成 UTF-8，不加 BOM。兩端簽章／驗章均使用這份 bytes。數字與字串的規則只影響簽章輸入，輸出檔仍保留正常 JSON 型別和可讀縮排。

## 內嵌 AES key

目前 AES key 與 ECDSA 簽章私鑰都內嵌在 validator.cpp，編譯後成為執行檔的一部分。原本的 `keys/secret_key.hex` 已移除。預設執行：

```powershell
.\validator.exe
```

加密工具使用 `--validator-source validator.cpp` 讀取同一把內嵌 AES key，所以更新測資不必重建外部 key 檔。CI 也使用此流程。validator 固定使用內嵌金鑰，無法透過參數覆寫。

AES 十六進位字串與 ECDSA PEM 私鑰現在以 DATA / MASK 兩組等長 XOR 位元組儲存，使用時才還原，離開使用範圍時清除該暫存字串。volatile 讀取避免編譯器將還原結果折疊成明文常數。加密工具會還原相同的 AES key，既有測資與公鑰不需更換。

這是混淆，無法防止逆向分析：兩組資料與還原程式都在執行檔內，執行中記憶體也會出現明文，函式庫內可能有暫存副本。OpenSSL 自身可能包含 `PRIVATE KEY` 等格式名稱，搜尋到這些字樣不代表找到實際私鑰。測試會檢查完整 AES key、PEM 的金鑰內容與私鑰數值未以明文出現在編譯產物中。

變更 key 時，將新內容與隨機等長 MASK 做 XOR，更新對應 DATA / MASK 並重新編譯；更換 AES key 需重新加密測資，更換簽章私鑰需更新公鑰。若需防止使用者取得簽章私鑰，應將簽章移到受控伺服器。
