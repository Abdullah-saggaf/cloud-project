# AI module: clinical note summarizer

A provider opens an appointment, presses **Summarize with AI**, and gets a short draft of the note they wrote. The draft is saved in `ClinicalNote.ai_summary` and labelled as an AI draft to check.

## How it works
1. `routes.py` checks that the signed-in provider owns the appointment. Another provider's note gives a 404.
2. `service.py` refuses an empty note or one over 12,000 characters. It replaces IC numbers, emails and phone numbers with labels. **Names written inside the note are not detected.**
3. `backends.py` sends the instructions and the note to the chosen service. It waits up to 20 seconds for an answer and does not retry.
4. The draft is saved. If the service fails, the provider sees a message and any earlier draft stays.

Logs hold only the kind of error, never the note or the answer.

## For the Portal module
- Include `ai/_summary.html` on the provider's appointment page, with a saved `note`. Leave it out of patient pages.
- Clear `ai_summary` when the note's text changes.
- The route is `ai.create_summary` (`POST /ai/notes/<id>/summary`). It returns to `provider.appointment`.

### Packages
Only the package for the chosen cloud is loaded, on first use.
```
oci==2.195.1              # AI_BACKEND=oci
openai==3.76.1            # AI_BACKEND=azure_openai
azure-identity==1.27.1    # Azure without an API key
```

### Settings
| Name | Needed for | Meaning |
|---|---|---|
| `AI_BACKEND` | all | `mock` (default, no AI), `oci`, `oracle_database` or `azure_openai` |
| `OCI_GENAI_REGION` | oci | Region that receives the request, such as `ap-singapore-1` |
| `OCI_COMPARTMENT_ID` | oci | OCID of the compartment that is charged |
| `OCI_GENAI_MODEL` | oci | A model name, such as `openai.gpt-oss-120b`, or a routing profile's OCID |
| `OCI_AUTH` | oci, optional | `resource_principal` (default, container instance), `instance_principal` (virtual machine) or `config_file` (your computer, reads `~/.oci/config`) |
| `AZURE_OPENAI_ENDPOINT` | azure_openai | `https://<resource>.openai.azure.com` |
| `AZURE_OPENAI_DEPLOYMENT` | azure_openai | The deployment's name, not the model's |
| `AZURE_OPENAI_API_KEY` | azure_openai, optional | Leave empty to use the app's managed identity. Never put it in a file that is shared |

A wrong or missing setting stops the app at startup with a message that names it.

## Test the connection
```
flask --app app ai check
```
It summarizes a made-up note and prints the model, the time taken and the answer. This is the "successful test invocation" screenshot for Q1(e)(ii). If it fails, it prints the cause.

## Oracle setup, checked against the documentation on 24 December 2026
- **Osaka runs the model itself.** Oracle [lists `openai.gpt-oss-120b` there on demand](https://docs.oracle.com/en-us/iaas/Content/generative-ai/model-endpoint-regions.htm), so set the region to `ap-osaka-1` and use the model's name. No routing profile is needed, and the note stays in Japan.
- **Singapore and Batam run no models themselves.** Create a [routing profile](https://docs.oracle.com/en-us/iaas/Content/generative-ai/cpu-only-regions.htm) there for `openai.gpt-oss-120b` with a target region such as Frankfurt, and use its OCID as `OCI_GENAI_MODEL`. The note is then processed in that target region, which matters for the PDPA discussion. A profile that lists regions but no model needs `<profile OCID>/<model name>`.
- **Privacy:** Oracle says it [does not keep prompts or answers](https://docs.oracle.com/en-us/iaas/Content/generative-ai/data-handling.htm), and that OpenAI gpt-oss, Meta and Cohere models are not sent to an outside company. Google and xAI models are.
- **Model choice:** Cohere models use a different request format and will not work here.
- **Permission without a stored key:** put the container instance in a dynamic group, then allow the group to use the model:
  ```
  ALL {resource.type = 'computecontainerinstance', resource.compartment.id = '<compartment OCID>'}
  allow dynamic-group <name> to use generative-ai-chat in compartment <compartment>
  allow dynamic-group <name> to read generative-ai-routing-profile in compartment <compartment>
  ```
  The third line is needed only with a routing profile. The Python SDK's documentation says read access to the profile is required, but the exact policy line was not shown in the pages checked, so confirm it when setting up.

## Inside the Oracle database, for an account without Generative AI
`AI_BACKEND=oracle_database` uses two parts of the database that come with an Always Free Autonomous Database. Nothing leaves the database, and there is no charge per request.
- **Symptom check:** a text classifier made with Oracle Machine Learning (support vector machine), trained on the 80 made-up English and Malay sentences in `triage_examples.txt`. When it is less than 40% sure, the keywords decide.
- **Note summary:** Oracle Text picks the main sentences. Word rules (`ALWAYS_KEEP` in `in_database.py`) add the first sentence and those that mention treatment, a likely diagnosis, an allergy, another risk or follow-up, in English and with common Malay words. It copies sentences and never writes new ones, so it cannot invent facts.
- **What a summary can still leave out:** the rules know words, not meaning. "Moderate depression.", "Eczema." or "Keep the wound dry." matches no rule, so it stays only if Oracle Text picks it. The same goes for symptoms, measurements and statements like "No fever." When anything is dropped, the last line says how many sentences, and the provider must check the draft against the note.

The database account needs `CREATE MINING MODEL` and `CTXAPP`, which `deploy/oracle/database.sql` gives. Build the model once, and again after changing the examples:
```
flask --app app ai train
```
Checked on a local Oracle Database on 25 December 2026: of 21 new sentences, 18 got the right specialty from the model, 2 more from the keywords, and 1 was wrong ("feeling very sad lately" went to family medicine). That is enough for a prototype, not for real patients.

## Azure setup, checked against the documentation on 24 December 2026
- Uses the [v1 Responses API](https://learn.microsoft.com/en-us/azure/foundry/openai/api-version-lifecycle), which needs no API version.
- Answers are [kept for 30 days by default](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/responses). The code turns this off with `store=False`.
- Create the resource in its own new resource group, away from other projects.

## Tests
```
python -m pytest tests/ai
```
The Oracle and Azure tests run the real SDKs against a fake server on this computer. They check what is sent and how answers and failures are handled. **No live Oracle or Azure account has been tried yet.**

## Symptom check for patients
`assistant.py` suggests which kind of doctor to book. It never diagnoses.

1. Fixed word lists in English and Malay look for signs of an emergency or of self-harm. These get the same advice every time, without asking the AI.
2. Otherwise the AI gets the description and the person's age, and must pick one of the specialties that can be booked here. IC numbers, emails and phone numbers are removed first.
3. If the AI fails, or answers anything else, simple keywords choose. The page says which of the two was used.

Nothing the patient writes is stored or logged. Each person can ask 20 times in 24 hours, which limits the cost. With `AI_BACKEND=mock`, only the word lists and keywords are used.

The help lines on the page were checked on 24 December 2026: [Befrienders KL](https://befrienders.org.my/?p=156) (24 hours) and [Talian HEAL 15555](https://findahelpline.com/organizations/talian-heal-15555-helpline) (8 am to midnight). The Health Ministry [plans to extend Talian HEAL](https://www.thestar.com.my/news/nation/2026/10/22/experts-good-call-to-run-helpline-round-the-clock) to 24 hours, so check again before showing this to real patients.
