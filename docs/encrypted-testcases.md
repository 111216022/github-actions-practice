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

使用現有的 `testcases/testcases.json` 作為測資來源。

```powershell
python scripts/crypto_testcases.py encrypt --input testcases/testcases.json --output testcases/testcases.enc.json --validator-source validator.cpp
.\validator.exe --testcases testcases/testcases.enc.json --certificate certificate.json --python python
python scripts/crypto_testcases.py verify --input certificate.json --public-key keys/public_key.pem
```

預設使用 validator 內既有的示範 ECDSA 私鑰簽章，對應公鑰為 `keys/public_key.pem`。AES secret key 內嵌在 validator.cpp 的 `EMBEDDED_AES_KEY`，編譯後也會存在 validator.exe 裡；預設不需要外部 key 檔案。keygen 不覆寫既有金鑰；certificate 輸出路徑也必須尚不存在，重跑請使用新檔名或移除舊結果。

自己的 ECDSA 金鑰可另外產生：

```powershell
python scripts/crypto_testcases.py keygen --private-key keys/signing_private.pem --public-key keys/signing_public.pem
.\validator.exe --testcases testcases/testcases.enc.json --private-key keys/signing_private.pem --certificate custom-certificate.json
python scripts/crypto_testcases.py verify --input custom-certificate.json --public-key keys/signing_public.pem
```

`--private-key` 僅供簽章，必須搭配 `--certificate`；不指定 certificate 時只執行測試。原有 `--input` / `--expected` 模式也可簽署結果。

手動解密：

```powershell
python scripts/crypto_testcases.py decrypt --input testcases/testcases.enc.json --output testcases/decrypted.json --validator-source validator.cpp
```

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

不再包含 results、passed_count、逐筆時間或其他重複欄位。逐筆判分、終端輸出維持不變。全部通過才讀取私鑰並簽章；有任何失敗回傳 1 且不產生憑證；設定、解密或輸出錯誤回傳 2。新版驗章後的整體 PASS 由 `passed == total` 判斷，不以 passed 是否非零判斷。驗章工具回傳 0 表示驗證成功，結果 PASS／FAIL 另行顯示。

`runtime_ns` 使用 steady_clock 從第一筆測試前計時到最後一筆判分與終端輸出完成，包括 Python 啟動、程式執行、判分及輸出，不包含前置解密、載入或後續簽章；奈秒是記錄單位，不代表時鐘有奈秒精度。

指定憑證輸出時，每筆測試先核對原始碼 SHA-256，再執行同一份已讀取的 bytes；簽章前再檢查檔案未變動。此綁定只涵蓋 hello.py，不涵蓋匯入的其他檔案。內嵌私鑰是示範用途，此專案未隔離不可信程式。

## 驗章與明文測資核對

```powershell
python scripts/crypto_testcases.py verify --input certificate.json --public-key keys/public_key.pem --testcases testcases/testcases.json
```

先驗章，再讀取指定的原始明文 JSON 計算 SHA-256。v4 不對密文計算雜湊，所以相同明文重新加密不影響核對。明文的空白、換行、BOM 都保留並納入雜湊；即使 JSON 意義相同，重新縮排測資檔也會造成不符。這與憑證 payload 的正規化是兩件事。

未提供測資時只驗章，顯示 `Testcases not checked`。不符時回傳 2 並顯示 `SHA-256 mismatch`。憑證縮排不影響驗章，修改 passed 或任何 payload 內容會驗章失敗。

原有 `--input`／`--expected` 模式會將實際讀入的 UTF-8 文字（移除 BOM、保留換行）組成單筆 JSON 陣列 `[{"id":"","input":"...","expected":"..."}]`，依下方正規化規則序列化成明文 JSON 後計算雜湊。驗證此模式可用 `--test-input input.txt --test-expected expected.txt` 重建相同 JSON。

v1／v2 字串 payload 仍使用原始字串 bytes 驗章；v3 物件 payload 仍依原正規化規則驗章，保留布林 passed 語意。舊 v2／v3 的 tests_hash_scope 為 encrypted-file-v1 時，仍須提供當初的密文；不會套用 v4 的明文規則。沒有 tests_sha256 的舊憑證只能驗章。

產生檔案仍須指定 `--certificate certificate.json`，輸出位置相對於終端機目前目錄。同名檔案已存在會拒絕覆寫，重跑請移走舊檔或另選輸出檔名。GitHub Actions 目前未指定憑證輸出參數。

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
.\validator.exe --testcases testcases/testcases.enc.json --python python
```

加密工具使用 `--validator-source validator.cpp` 讀取同一把內嵌 AES key，所以更新測資不必重建外部 key 檔。CI 也使用此流程。`--secret-key` 仍可選填作為測試／自訂 key 的覆寫參數，明確指定但不存在的檔案會報錯，不會自動回退到內嵌 key。

AES 十六進位字串與 ECDSA PEM 私鑰現在以 DATA / MASK 兩組等長 XOR 位元組儲存，使用時才還原，離開使用範圍時清除該暫存字串。volatile 讀取避免編譯器將還原結果折疊成明文常數。加密工具會還原相同的 AES key，既有測資與公鑰不需更換。

這是混淆，無法防止逆向分析：兩組資料與還原程式都在執行檔內，執行中記憶體也會出現明文，函式庫內可能有暫存副本。OpenSSL 自身可能包含 `PRIVATE KEY` 等格式名稱，搜尋到這些字樣不代表找到實際私鑰。測試會檢查完整 AES key、PEM 的金鑰內容與私鑰數值未以明文出現在編譯產物中。

變更 key 時，將新內容與隨機等長 MASK 做 XOR，更新對應 DATA / MASK 並重新編譯；更換 AES key 需重新加密測資，更換簽章私鑰需更新公鑰。若需防止使用者取得簽章私鑰，應將簽章移到受控伺服器。
