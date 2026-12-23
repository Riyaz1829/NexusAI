# Evaluation

Every number here comes from a real run on 2026-12-23 on a Windows 11 laptop (CPU only). Raw outputs are
committed in [`ml/results/`](../ml/results), or are stored in the model registry and readable through the API.
Each figure is a **single run on a single split**; nothing here comes with a confidence interval.

## Machine learning

**Setup.** This is the app's default for every model: stratified 80/20 split, seed 42. Preprocessing is median
imputation and standard scaling for numeric columns, and most-frequent imputation plus one-hot encoding for
categorical ones. All models in a comparison share one training group, so they see the same rows.

### Bank Marketing: will the client subscribe a term deposit? (classification)

UCI Bank Marketing, `bank-additional-full.csv`, 41,188 rows. `duration` is dropped because it is only known after
the call (target leakage). Target `y`, positive class `yes`. The test set has 8,238 rows, **11.3% positive**.
Predicting "no" for everyone already scores **88.7% accuracy**, so accuracy is not the metric to judge by.

| Model | Accuracy | Balanced acc. | Precision | Recall | **F1** | ROC AUC |
|---|---|---|---|---|---|---|
| Logistic regression (sklearn) | 0.901 | 0.603 | 0.691 | 0.219 | 0.332 | 0.801 |
| Random forest (sklearn, 200 trees) | 0.902 | 0.629 | 0.658 | 0.276 | **0.389** | 0.800 |
| PyTorch MLP 64-32 (in the app) | 0.901 | 0.597 | 0.704 | 0.205 | 0.317 | **0.806** |
| Keras MLP 64-32 (TensorFlow demo, not in the app) | 0.901 | n/a | 0.668 | 0.238 | 0.351 | 0.805 |

What this means: every model ranks clients far better than chance (AUC of about 0.80). At the default 0.5
threshold, though, they catch only 20–28% of subscribers. A campaign would pick a threshold for the recall it
needs; NexusAI reports the probabilities, so that choice is possible. The two MLPs share an architecture and
split. Their difference (F1 0.317 vs 0.351) is within the run-to-run noise you would expect from a single seed,
so it should not be read as one framework beating the other.

### California Housing: median house value (regression)

From StatLib via scikit-learn, 20,640 rows. The target is `median_house_value_100k` (units of $100,000).

| Model | R² | MAE | RMSE | MAPE |
|---|---|---|---|---|
| Linear regression | 0.576 | 0.533 | 0.746 | 32.0% |
| Random forest | **0.806** | **0.326** | **0.504** | **18.8%** |

The random forest captures the non-linear location effects that a linear model cannot. A typical error is still
about $33k, so this is a demonstration, not a valuation tool.

### Online Retail II, customer segments (K-Means)

5,878 customers, each with recency, frequency, monetary value and average order value (from UCI Online Retail II).

| Version | Rule | k | Silhouette | Cluster sizes |
|---|---|---|---|---|
| v1 (before the fix, kept in the registry) | maximum silhouette | 2 | 0.929 | 5,858 / 20 |
| v2 (current) | log1p on skewed features, then maximum silhouette among k whose smallest cluster ≥ 2% | 2 | 0.353 | 3,062 (52%) / 2,816 (48%) |

The high silhouette in v1 came from isolating 20 extreme customers. That is a real separation, but it is useless
as segmentation. v2 has a lower silhouette, but its segments are usable: a broad "occasional" and an "engaged"
group. Both versions are kept so the change can be audited.

### TensorFlow/Keras demo

`ml/tensorflow_demo/train_keras_mlp.py` runs in its own virtual environment (`.venv-tf`, TensorFlow 2.22.1,
Keras 3.16) and is **not** a dependency of the backend. It mirrors the app's PyTorch MLP: same data, split,
preprocessing, 64-32 architecture, AdamW, and early stopping with patience 6. It ran 17 epochs and restored the
best weights from epoch 11. Results: [`ml/results/keras_bank_mlp.json`](../ml/results/keras_bank_mlp.json).

## Document research (RAG)

**Corpus and labels.** The corpus is the five synthetic Larkspur documents (2 PDF, DOCX, Markdown, TXT), split
into 14 chunks (800 characters, 120 overlap) and embedded with `all-MiniLM-L6-v2`. The labels are
[`ml/data/rag_eval_set.json`](../ml/data/rag_eval_set.json): 30 answerable questions (gold document, page and
answer terms) and 10 unanswerable ones.

### Retrieval: [`ml/training/rag_evaluate.py`](../ml/training/rag_evaluate.py)

| hit@1 | hit@3 | hit@5 | MRR |
|---|---|---|---|
| 0.90 | 1.00 | 1.00 | 0.95 |

With only 14 chunks, retrieval is easy; expect lower numbers on a real document set.

**Threshold calibration.** This follows Phase 1 decision 6: keep at least 90% of answerable questions, then
reject as many unanswerable ones as possible.

| Distance threshold | Answerable kept | Unanswerable rejected by the threshold |
|---|---|---|
| 0.55 (previous uncalibrated default) | 73% | 70% |
| **0.66 (calibrated, in use)** | **97%** | 50% |

The threshold alone separates poorly here, because the unanswerable questions are about the same company and
topics. The second gate is the answer layer. The LLM must judge the context sufficient, and its answer must be
supported by retrieved passages (citation verification or attribution).

### End to end through the API: [`ml/training/rag_end_to_end.py`](../ml/training/rag_end_to_end.py), llama3.2 3B

| | Result |
|---|---|
| Answerable questions answered **correctly** (status answered, gold document cited, answer contains the gold figure) | **28 / 30** |
| Unanswerable questions answered "not found" | **10 / 10** (no fabricated answers) |
| Before today's fixes (threshold 0.55, no attribution) | 22 / 30 and 10 / 10 |

The two misses are "What share of sales came from the online channel?" and "What is the minimum password length?".
For the first, the model reported that the retrieved context did not answer the question. For the second, the
model's answer carried no citation and did not pass attribution. Both came back "not found". That is the safe failure. Results: [`ml/results/rag_end_to_end.json`](../ml/results/rag_end_to_end.json).

**Limits of attribution.** Attribution checks that an answer is *supported* by a passage, not that it *interprets*
the question correctly. In an agent run, the question "the refund window for the returns policy" was answered
"14 days". That is the refund-processing time in the passage, while the return window is 30 days. The answer is
labelled "attributed by backend" and shown next to the highlighted passage, so the reader can check it, but the
check is not a guarantee.

## Agents with a real LLM

The request "Analyse dataset 1, check the returns policy for the refund window, and produce a report" was run with
llama3.2:

* **Before the fixes**, the run completed with errors. The planner invented two column names, and the summary
  misdescribed the results.
* **First run after the column fix**, the run failed. llama3.2 planned only a report step.
* **After plan reconciliation**, all four runs (runs 5–8) completed: data analysis, then document research, then
  the report. Each run notes that the LLM plan was rejected and the keyword plan used instead.

This shows how a 3B model behaves as a planner: unreliable without validation. NexusAI treats its plan as a
proposal and checks it.
