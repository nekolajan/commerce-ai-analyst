# AI analyst accuracy: raw tables vs semantic layer

Model: `claude-haiku-5-5` · 30 questions · results 20261213-114917.jsonl

| Agent | Correct | Accuracy | Avg tool calls | Avg seconds | Tokens (in/out) |
|---|---:|---:|---:|---:|---:|
| raw | 10/30 | 33% | 14.3 | 39 | 2,186,742 / 158,840 |
| semantic | 30/30 | 100% | 3.2 | 12 | 277,805 / 19,263 |

| Data problem in the question | raw agent | semantic agent |
|---|---:|---:|
| E1 | 5/20 | 20/20 |
| E2 | 4/14 | 14/14 |
| E3 | 1/7 | 7/7 |
| E4 | 7/17 | 17/17 |
| E5 | 0/3 | 3/3 |
| E6 | 1/8 | 8/8 |
| none | 2/3 | 3/3 |
