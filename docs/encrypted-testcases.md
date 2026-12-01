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

測資以 `testcases/testcases.json` 為維護來源，直接編輯其中的 `id`、`input`、`expected`。
原本 `testcases/sum` 的 24 個文字檔已合併並移除，不必再執行合併工具。
`scripts/merge_testcases.py` 保留作為匯入其他成對文字測資的工具，可用 `--source` 和 `--output` 指定位置。

```powershell
python scripts/crypto_testcases.py secret-keygen --secret-key keys/secret_key.hex
python scripts/crypto_testcases.py encrypt --input testcases/testcases.json --output testcases/testcases.enc.json --secret-key keys/secret_key.hex
.\validator.exe --testcases testcases/testcases.enc.json --secret-key keys/secret_key.hex --certificate certificate.json --python python
python scripts/crypto_testcases.py verify --input certificate.json --public-key keys/public_key.pem
```

預設使用 validator 內既有的示範 ECDSA 私鑰簽章，對應公鑰為 `keys/public_key.pem`。AES secret key 由檔案載入。keygen 不覆寫既有金鑰；certificate 輸出路徑也必須尚不存在，重跑請使用新檔名或移除舊結果。

修改 JSON 後，重跑 `encrypt` 即可更新密文，不必重新產生 secret key。
GitHub Actions 會從 JSON 重新產生當次使用的 AES key 與密文，再執行 validator，不依賴舊文字檔或本機金鑰。

自己的 ECDSA 金鑰可另外產生：

```powershell
python scripts/crypto_testcases.py keygen --private-key keys/signing_private.pem --public-key keys/signing_public.pem
.\validator.exe --testcases testcases/testcases.enc.json --secret-key keys/secret_key.hex --private-key keys/signing_private.pem --certificate custom-certificate.json
python scripts/crypto_testcases.py verify --input custom-certificate.json --public-key keys/signing_public.pem
```

`--private-key` 僅供簽章，必須搭配 `--certificate`；不指定 certificate 時只執行測試。原有 `--input` / `--expected` 模式也可簽署結果。

手動解密：

```powershell
python scripts/crypto_testcases.py decrypt --input testcases/testcases.enc.json --output testcases/decrypted.json --secret-key keys/secret_key.hex
```

## 格式與驗證行為

即使副檔名是 `.enc.json`，密文仍為二進位：`TESTCASES-ENC-v2\0`、12-byte 隨機 nonce、AES-GCM 密文、16-byte tag。標頭也納入完整性驗證。每次加密產生新 nonce；舊 ECDH v1 密文需從原始測資重新加密。

validator 在 GCM 驗證通過後才解析測資 JSON；錯誤 key、竄改及無效測資會在執行 hello.py 前回傳 2。解密與簽章皆在 C++ 內完成，不需要 Python cryptography。測資 JSON 不另存明文檔，但單筆輸入會以暫存串流傳給受測程式。

Certificate 是 JSON envelope：`payload` 是原始 JSON 字串，`signature` 是 DER 簽章的十六進位表示。簽章涵蓋 payload 的 UTF-8 bytes，包括整體 `passed` 與各筆 id、passed、timeout、exit_code；啟動失敗項目只有 id 和 passed。驗章前不可重新序列化 payload。

全部通過回傳 0，有失敗回傳 1，兩者都可產生簽章。參數、解密或憑證輸出失敗回傳 2。Python verify 成功表示簽章有效，仍需讀取 PASS / FAIL。此 certificate 是結果報告，不是 X.509 憑證；未綁定提交身分，也不提供防重播保證。

## 金鑰信任範圍

內嵌私鑰屬於示範用途，可從原始碼或執行檔取得。正式用途應在受信任環境保管私鑰，驗證者需另行取得可信公鑰。本專案沒有沙箱隔離，hello.py 與 validator 同權限執行，可能讀取金鑰；本機內嵌金鑰不是對抗不可信程式的安全邊界。已公開的明文測資也不會因加密而變成秘密。

編譯後執行 `python -m unittest discover -s tests -v`，測試包含 AES 互通、錯誤 key、密文竄改，以及 ECDSA 的 PASS / FAIL、錯誤公鑰和報告竄改。
