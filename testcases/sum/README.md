# 兩數相加測資

12 組測資已集中存放於 [testcases.json](../testcases.json)，原本 01～12 的輸入與答案文字檔已移除。
每筆包含 `id`、`input`、`expected`；請直接修改 JSON，再依[加密測資說明](../../docs/encrypted-testcases.md)重新加密。
JSON 的 `sum/01_positive` 等 id 是名稱，不是必須存在的檔案路徑。

每組獨立執行 hello.py，讀取兩個整數並輸出總和。
空白與換行的內容請看[測資逐行說明](../../docs/test-data-lines.md)。

| 編號 | 情境 | 正確答案 |
| --- | --- | --- |
| 01_positive | 2 + 3 | 5 |
| 02_zero | 0 + 0 | 0 |
| 03_zero_operand | 0 + 42 | 42 |
| 04_negative | -12 + -8 | -20 |
| 05_mixed_positive | -7 + 20 | 13 |
| 06_mixed_negative | 7 + -20 | -13 |
| 07_cancel | 123456789 + -123456789 | 0 |
| 08_large | 1000000000 + 1000000000 | 2000000000 |
| 09_int_max | 2147483646 + 1 | 2147483647 |
| 10_int_min | -2147483647 + -1 | -2147483648 |
| 11_separate_lines | 18、24 放在不同的行 | 42 |
| 12_whitespace | 18、24 之間使用 Tab，開頭含空格 | 42 |
