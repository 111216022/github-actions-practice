# 測資逐行說明

本頁說明 examples 的兩個文字檔，以及 testcases/testcases.json 中 12 組測資的 input 與 expected。原本的 24 個文字測資檔已移除。行號表示各欄位字串內的行號，不是 JSON 檔的行號。

內容欄使用字串表示法：雙引號用來標示範圍，不是檔案內容；`\n` 代表 LF 換行、`\r\n` 代表 CRLF 換行、`\t` 代表 Tab。引號內的空格也屬於實際資料。

輸入檔提供兩個整數，`split()` 會以空格、Tab 或換行分隔它們。答案檔是預期的總和；validator 會統一換行格式，並忽略最多一個結尾換行。

| 檔案或 JSON 測資欄位 | 行號 | 原始內容（含換行） | 這一行的用途 |
| --- | --- | --- | --- |
| [examples/expected.txt](../examples/expected.txt) | 1 | `"5\n"` | 預期答案為 5，用來比對 hello.py 的標準輸出。 |
| [examples/input.txt](../examples/input.txt) | 1 | `"2 3\n"` | 提供第一個整數 a = 2 與第二個整數 b = 3。 |
| [sum/01_positive / expected](../testcases/testcases.json) | 1 | `"5\n"` | 預期答案為 5，用來比對 hello.py 的標準輸出。 |
| [sum/01_positive / input](../testcases/testcases.json) | 1 | `"2 3\n"` | 提供第一個整數 a = 2 與第二個整數 b = 3。 |
| [sum/02_zero / expected](../testcases/testcases.json) | 1 | `"0\n"` | 預期答案為 0，用來比對 hello.py 的標準輸出。 |
| [sum/02_zero / input](../testcases/testcases.json) | 1 | `"0 0\n"` | 提供第一個整數 a = 0 與第二個整數 b = 0。 |
| [sum/03_zero_operand / expected](../testcases/testcases.json) | 1 | `"42\n"` | 預期答案為 42，用來比對 hello.py 的標準輸出。 |
| [sum/03_zero_operand / input](../testcases/testcases.json) | 1 | `"0 42\n"` | 提供第一個整數 a = 0 與第二個整數 b = 42。 |
| [sum/04_negative / expected](../testcases/testcases.json) | 1 | `"-20\n"` | 預期答案為 -20，用來比對 hello.py 的標準輸出。 |
| [sum/04_negative / input](../testcases/testcases.json) | 1 | `"-12 -8\n"` | 提供第一個整數 a = -12 與第二個整數 b = -8。 |
| [sum/05_mixed_positive / expected](../testcases/testcases.json) | 1 | `"13\n"` | 預期答案為 13，用來比對 hello.py 的標準輸出。 |
| [sum/05_mixed_positive / input](../testcases/testcases.json) | 1 | `"-7 20\n"` | 提供第一個整數 a = -7 與第二個整數 b = 20。 |
| [sum/06_mixed_negative / expected](../testcases/testcases.json) | 1 | `"-13\n"` | 預期答案為 -13，用來比對 hello.py 的標準輸出。 |
| [sum/06_mixed_negative / input](../testcases/testcases.json) | 1 | `"7 -20\n"` | 提供第一個整數 a = 7 與第二個整數 b = -20。 |
| [sum/07_cancel / expected](../testcases/testcases.json) | 1 | `"0\n"` | 預期答案為 0，用來比對 hello.py 的標準輸出。 |
| [sum/07_cancel / input](../testcases/testcases.json) | 1 | `"123456789 -123456789\n"` | 提供第一個整數 a = 123456789 與第二個整數 b = -123456789。 |
| [sum/08_large / expected](../testcases/testcases.json) | 1 | `"2000000000\n"` | 預期答案為 2000000000，用來比對 hello.py 的標準輸出。 |
| [sum/08_large / input](../testcases/testcases.json) | 1 | `"1000000000 1000000000\n"` | 提供第一個整數 a = 1000000000 與第二個整數 b = 1000000000。 |
| [sum/09_int_max / expected](../testcases/testcases.json) | 1 | `"2147483647\n"` | 預期答案為 2147483647，用來比對 hello.py 的標準輸出。 |
| [sum/09_int_max / input](../testcases/testcases.json) | 1 | `"2147483646 1\n"` | 提供第一個整數 a = 2147483646 與第二個整數 b = 1。 |
| [sum/10_int_min / expected](../testcases/testcases.json) | 1 | `"-2147483648\n"` | 預期答案為 -2147483648，用來比對 hello.py 的標準輸出。 |
| [sum/10_int_min / input](../testcases/testcases.json) | 1 | `"-2147483647 -1\n"` | 提供第一個整數 a = -2147483647 與第二個整數 b = -1。 |
| [sum/11_separate_lines / expected](../testcases/testcases.json) | 1 | `"42\n"` | 預期答案為 42，用來比對 hello.py 的標準輸出。 |
| [sum/11_separate_lines / input](../testcases/testcases.json) | 1 | `"18\n"` | 提供整數 a = 18；另一個整數放在另一行，測試分行輸入。 |
| [sum/11_separate_lines / input](../testcases/testcases.json) | 2 | `"24\n"` | 提供整數 b = 24；另一個整數放在另一行，測試分行輸入。 |
| [sum/12_whitespace / expected](../testcases/testcases.json) | 1 | `"42\n"` | 預期答案為 42，用來比對 hello.py 的標準輸出。 |
| [sum/12_whitespace / input](../testcases/testcases.json) | 1 | `"  18\t24\n"` | 提供第一個整數 a = 18 與第二個整數 b = 24。開頭有兩個空格，兩數之間用 Tab 分隔，測試空白解析。 |
