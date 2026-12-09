# Model cost estimate

The standard offline workflow used for the submitted evaluations and live run made zero model calls and spent USD 0. Factory simulator costs are scored separately in RM.

The optional advisory classifier uses GPT-5.4 mini. OpenAI's standard rates checked on 9 December 2026 were USD 0.75 per million input tokens and USD 4.50 per million output tokens. Each advisory call sends one short fictional message, instructions and a schema. The figures below assume 500 input tokens, 80 output tokens, four reviews per working day, no caching discounts and zero retries. These are estimate inputs. There is no provider usage receipt for this submission.

| Model use | Input tokens | Output tokens | Estimated USD |
| --- | ---: | ---: | ---: |
| One advisory call | 500 | 80 | 0.000735 |
| One working day (4 reviews) | 2,000 | 320 | 0.00294 |
| One 25-day scenario (100 reviews) | 50,000 | 8,000 | 0.07350 |
| One 22-working-day month (88 reviews) | 44,000 | 7,040 | 0.06468 |

Per attempt the formula is `(input_tokens × 0.75 + output_tokens × 4.50) / 1,000,000`. With a planning allowance of 1,000 input tokens and the hard cap of 160 output tokens, an illustrative 200-attempt session would cost USD 0.294. The input allowance is an estimate, and the review cache cap is scoped to one desk process. Identical review text is cached during that process. Consult provider usage logs for actual billed tokens if the model is enabled. Rates exclude any tax, conversion or hosting charges.

[OpenAI GPT-5.4 mini model and pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini)
