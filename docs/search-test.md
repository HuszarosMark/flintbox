# Search test: how well Flintbox RAG finds and answers

How often does the chat model get the passage that holds the answer, and how often does it answer right? All measurements of the
search are on this page, also those that spoke against a change. How the search works: [Flintbox RAG](rag.md#search).

**The computer:** a laptop with an i7-11800H and 64 GB of RAM. The embedding model `bge-m3` and the ranking model `bge-reranker-v2-m3` ran on
the processor, so the times are those of a computer whose graphics card is busy with the chat model. Measured on 29 and 30 December 2026.

**The questions:**

| Set | Documents | Questions |
|---|---|---|
| **Benchmark** ([`scripts/rag_eval`](../scripts/rag_eval)) | 14 short invented company documents and tables, Hungarian and English, and Flintbox's documentation | 90, and 6 that no document answers |
| **New questions** | 6 invented Hungarian handbooks of about 19,000 characters each, Flintbox's documentation, and a technical document of 230,000 characters | 135 |

The new questions were written by a language model from passages picked at random, in other words than the passage, and each with an exact
quote that holds the answer. They were not used to choose the settings. "Found" means that this quote, from the right
document, is in the text that the chat model gets.

## The result

| | Benchmark | New questions | Time per search |
|---|---|---|---|
| 1.1.0, with the ranking model | 87 % | 93 % | 2.7 to 3.1 s |
| Now, without the ranking model | 87 % | 93 % | under 0.1 s |
| **Now, with the ranking model** | **97 %** | **97 %** | 3.1 to 3.4 s |

Where the passage stands in the list, with the ranking model and before its surroundings are added:

| The right passage is | 1.1.0: benchmark | 1.1.0: new questions | Now: benchmark | Now: new questions |
|---|---|---|---|---|
| the first result | 67 % | 83 % | 66 % | 85 % |
| among the first 5 | 84 % | 92 % | **89 %** | **96 %** |
| among the first 8 (these go to the model) | 87 % | 93 % | **96 %** | **96 %** |

## Are the answers right?

Qwen4-35B-A3B answered every question from the text of the search, without thinking and without a second search. The same model then marked each
answer against the passage of the document that holds the truth.

| Right answers | 1.1.0 | Now |
|---|---|---|
| Benchmark, 90 questions | 75 (83 %) | **82 (91 %)** |
| New questions, 135 | 125 (93 %) | **129 (96 %)** |
| **Together, 225** | **200 (89 %)** | **211 (94 %)** |
| No document has the answer, 6 questions: the model says so | 6 | 6 |

- 18 questions were answered better than with 1.1.0 and 7 worse.
- **When the passage was there, 96 % of the answers were right** (210 of 218). When it was not, only 1 of 7: nearly always the model then said that
  the information is missing. So a better search is what helps most.
- The 14 answers of the new version that did not count as right were read by hand. At least two of them were right; the marks are rather
  too strict than too kind. Of 14 answers picked at random among the right ones, one was debatable.

### With thinking

The same model, the same texts, but it thinks before it answers. This is what it does by itself in the research chat (*Thinking: auto*):

| Right answers, present version | Without thinking | With thinking |
|---|---|---|
| Benchmark, 90 questions | 82 (91 %) | **86 (96 %)** |
| New questions, 135 | 129 (96 %) | **131 (97 %)** |
| **Together, 225** | **211 (94 %)** | **217 (96 %)** |
| When the passage was there, 218 | 210 (96 %) | **215 (99 %)** |
| No document has the answer, 6 questions: the model says so | 6 | 6 |
| Time per answer, asked one after the other (median of 12) | 3.0 s | 4.6 s |

8 answers became right and 2 were no longer counted as right; one of those two was in fact right. A difference this small can partly be chance. Thinking does not bring back a passage
that the search missed (2 of 7 right instead of 1). Other models can think much longer.

## Does the check of the answers work?

Flintbox [compares an answer with its excerpts](rag.md#checking-the-answer). Measured on 1 and 2 January 2027 with Qwen4-35B-A3B (UD-Q3_K_XL) on an RTX 3060
laptop, on real answers to questions of the benchmark. The errors were put in on purpose:

| Error | Found |
|---|---|
| A changed number | 24 of 26 |
| A changed identifier (`PS-118` → `PS-119`) | 21 of 21 |
| The citation of another excerpt | 9 of 11 |
| A statement turned into its opposite, or one that no excerpt holds (by the model) | 15 of 15 |
| An invented sentence hidden in a long answer (by the model) | 15 of 15 |

Marked although they were right: 3 of 147 statements by the first step, none of 115 by the model. With Flintbox's engine the model needs 3 to 7 seconds, with
PolyStrata 1 to 8. The sets are small, and the errors are clear ones: take the numbers as a sign, not as a promise.

**Answers from the web,** 2 January 2027, the same model: 18 questions such as "Compare the Raspberry Pi 4 and 5" or little known facts, 12 of them answered from
the web. Models add a lot from memory to what they find: 17 of 91 statements held a figure or name that is on none of the pages, and all 34 figures and
names marked were really absent. Among them were real mistakes, such as wrong years for three of the four reactors of a power station. Of errors put
in on purpose, 10 of 12 changed numbers and 13 of 14 changed addresses were found. An invented sentence was found by the model in 9 of 11 answers;
in the two long ones it took the sentence for a slip and skipped it.

**Tried and not taken:** more rules for honesty in the instructions of the chat (look up what is not common knowledge, mark what is from memory).
The same model already said so for all 10 invented things it was asked about and for all 10 questions the documents do not answer. With 16
little known facts, four times each, it answered wrongly without a search 0 times with the old instructions and 3 times with the new ones.
With the web both had 15 of 16 right, without it most were wrong: for facts a source helps, not an instruction. The questions are in
[`scripts/honesty`](../scripts/honesty).

## By kind of question

Found with the ranking model, among the 8 passages of 1.1.0, and now with their surroundings:

| Set | Kind of question | Questions | 1.1.0 | Now |
|---|---|---|---|---|
| Benchmark | Hungarian, worded differently from the document | 34 | 91 % | **97 %** |
| | Tables, part numbers, error codes | 12 | 100 % | 100 % |
| | Hungarian without accents | 8 | 88 % | **100 %** |
| | English, invented documents | 14 | 86 % | **100 %** |
| | English, Flintbox's documentation | 10 | 80 % | **100 %** |
| | Hungarian question, English document | 12 | 67 % | **83 %** |
| New | Hungarian, long handbooks | 60 | 98 % | **100 %** |
| | English | 47 | 91 % | **96 %** |
| | Hungarian question, English document | 28 | 82 % | **93 %** |

A question in another language than the document is still the hardest. If the answer seems to be missing, ask in the language of the document.

## How many passages should the ranking model read?

Passages of 400 characters; found among the first 8, without surroundings:

| Read again | Benchmark | New questions |
|---|---|---|
| none | 86 % | 90 % |
| 12 | 89 % | 93 % |
| **24** | **96 %** | **96 %** |
| 36 | 93 % | 96 % |
| 48 | 93 % | 97 % |

Its time grows with the text it reads: 48 passages take about twice as long as 24 and are no better.

## How long should a passage be?

An earlier run on the benchmark, with an embedding model but without the ranking model. "Fits" counts everything that goes into 9,000
characters, best passages first:

| Characters | First result | Among the first 8 | Fits into 9,000 characters |
|---|---|---|---|
| **400** | 61 % | 84 % | **97 %** |
| 800 | 57 % | 82 % | 90 % |
| 1,600 | 58 % | 89 % | 89 % |

With the ranking model, among the first 8: 800 characters and 12 passages 86 %, 800 and 30 passages 90 % (6.4 s), 400 and 24 passages 94 %
(3.1 s).

**Without an embedding model** the longer passage is better, so such knowledge bases keep 800. Found by words alone, among the first 8, in
brackets with surroundings:

| Characters | Benchmark | New questions |
|---|---|---|
| 400 | 59 % (63 %) | 70 % (70 %) |
| 600 | 60 % (67 %) | 69 % (70 %) |
| **800** | **62 % (69 %)** | **72 % (72 %)** |

By words alone a Hungarian question finds almost nothing in an English document (8 % and 25 %): that takes an embedding model.

## Several searches per question

The chat model wrote two rewordings of every question, one of them in English, and all three were searched. That took 1.0 s per question
(median) with Qwen4-35B-A3B on another computer. Among the first 8, with 24 passages read again:

| | Benchmark | New questions |
|---|---|---|
| **One search** | **96 %** | **96 %** |
| Three searches | 98 % | 96 % |

A second more for so little: not built in. The research chat already words its question anew when the first excerpts do not answer it.

## Earlier versions

The first 66 questions of the benchmark, as measured then:

| | First result | Among the first 3 | Among the first 5 | Tables and identifiers, first 5 | Time |
|---|---|---|---|---|---|
| 0.17.3 | 48 % | 73 % | 82 % | 83 % | 0.3 s |
| 0.18, without the ranking model | 55 % | 71 % | 80 % | 100 % | 0.3 s |
| 0.18, with the ranking model | 67 % | 83 % | 88 % | 100 % | 2.9 s |

## Pictures

Can a photo be found with a Hungarian question? 400 pictures were indexed: 360 photos of [Crossmodal-3600](https://google.github.io/crossmodal-3600/)
and 40 made-up ones with printed Hungarian text (receipts, signs, labels, notes), slightly turned and blurred. The questions: the shorter of two
Hungarian captions that people wrote for each photo, 58 short searches such as "yellow bus", and one question for each picture with text. The short
ones were written before any description was seen. Only the one picture that a question was made for counts. Search with `bge-m3` and the ranking
model. The table shows how often the picture was **among the first five**:

| What was indexed | Photos, by a caption | Photos, by a few words | Pictures with text | Time per picture |
|---|---|---|---|---|
| **Flintbox: text by Windows, description by Qwen3.5 4B in Hungarian** | **86 %** | **86 %** | **100 %** | 1.3 s |
| Text by Windows only | – | – | 85 % | 0.2 s |
| Qwen3.5 4B, instruction in Hungarian | 88 % | 83 % | 100 % | 1.3 s |
| Qwen3.5 4B, descriptions in English | 75 % | 78 % | 98 % | 0.9 s |
| Qwen3.5 2B, instruction in Hungarian | 76 % | 69 % | 98 % | 0.6 s |
| Qwen3.5 2B, descriptions in English | 75 % | 67 % | 95 % | 0.4 s |
| *For comparison: the other caption, written by a person* | *86 %* | *90 %* | | |

- **Descriptions in the language of the questions** are found better. That is why the page asks for the language.
- **Many pictures:** with 3,240 more photos in the index (these with captions by people instead of descriptions), the third row fell to 64 %,
  57 % and 98 %. Many photos of a big library fit the same few words.
- Most misses are wrong descriptions: the 4B model took tadpoles for insect eggs and did not recognise a ferret.
- The descriptions were made on a laptop's RTX 3060 with 6 GB: with the 4B model two at a time, about 65 tokens per second each, with the 2B model four at a
  time, about 85 each. The times of the two are therefore not directly comparable. The made-up pictures have clean print; crumpled or handwritten paper is
  harder. With 58 and 40 questions, one is about 2 %.

## How far to trust it

- With 90 and 135 questions, one question is about 1 %. Differences of 2 or 3 % can be chance.
- The settings were chosen on the benchmark. The new questions check them, but a model wrote them from single passages; questions that need
  several documents at once are not among them.
- Repeated runs differed by one question, because Flintbox's documentation, part of the documents, had changed in between.
- Your documents are different. Scans with recognition errors, drawings and forms are not in the test.

## Run it yourself

```
python scripts/rag_eval/run.py                                           # by words only, no model needed
python scripts/rag_eval/run.py --embed http://127.0.0.1:8191/v1 --rerank http://127.0.0.1:8192
```

The second line needs two `llama-server` programs, started with `--embedding` and `--reranking`. `--answer <chat server> --chat <model>` lets a
model answer too. It uses a temporary data folder; your knowledge bases are not touched. The search by words runs as a test on every change.
