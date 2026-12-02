# AI analyst accuracy: raw tables vs semantic layer

Model: `claude-haiku-5-5` · 30 questions · results 20261202-174647.jsonl

| Agent | Correct | Accuracy | Avg tool calls | Avg seconds | Tokens (in/out) |
|---|---:|---:|---:|---:|---:|
| raw | 11/30 | 37% | 14.4 | 42 | 1,976,679 / 147,730 |
| semantic | 30/30 | 100% | 2.6 | 12 | 228,208 / 16,260 |

| Data problem in the question | raw agent | semantic agent |
|---|---:|---:|
| E1 | 6/20 | 20/20 |
| E2 | 5/14 | 14/14 |
| E3 | 2/7 | 7/7 |
| E4 | 7/17 | 17/17 |
| E5 | 0/3 | 3/3 |
| E6 | 2/8 | 8/8 |
| none | 2/3 | 3/3 |
