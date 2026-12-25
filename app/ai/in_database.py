"""AI that runs inside the Oracle database, for accounts without Generative AI.

- Symptom check: a text classifier made with Oracle Machine Learning.
- Note summary: Oracle Text picks the main sentences. Word rules add the first one and
  those that mention treatment, a diagnosis, an allergy or follow-up. Sentences are copied
  word for word, so nothing is invented. A last line counts the sentences left out.

Nothing leaves the database. Run `flask --app app ai train` once before use.
"""
import re
from pathlib import Path

from ..extensions import db

EXAMPLES = Path(__file__).with_name("triage_examples.txt")
MODEL = "MEDICONNECT_TRIAGE"
POLICY = "MEDICONNECT_TEXT"  # how Oracle Text splits text into words
MIN_CONFIDENCE = 0.4  # five specialties, so a pure guess is 0.2

# A new line, unless it follows a heading such as "Plan:", or the end of a sentence.
# "b.d. for 7 days" and "Dr. Lim" are not the end of a sentence.
SENTENCE_END = re.compile(
    r"(?<!:)\s*\n\s*"
    r"|(?<=[.!?])(?<!\b\w\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)\s+(?![a-z])"
)

# A sentence that matches any of these stays in the summary. Keeping one too many is
# safer than dropping a treatment, so the lists are generous.
ALWAYS_KEEP = re.compile(r"""
    # Amounts: 500 mg, 1%, 2 puffs, one tablet
    (\d | \b(half|one|two|three|four|five|six)\b) \s*
        ( % | (mg|mcg|[µμ]g|g|ml|iu|units?|puffs?|drops?|sprays?|tabs?|tablets?|caps?|capsules?
          |sachets?|patch(es)?|tsp|tbsp|teaspoons?|tablespoons?|biji|titis)\b )

    # How often and how long: twice a day, 3x/day, every 6 hours, b.d., 5/7 (five days)
    | \b(once|twice|thrice|times?|\d\s*x) \s* (a|per|each|every|/)? \s* (day|daily|night|week)
    | \b(daily|nightly|weekly|hourly|sehari|setiap)\b
    | \bevery\s+(\d|other|two|three|four|six|eight|twelve|hour|morning|evening|night|day)
    | \b(at\s(night|bedtime)|(as|when|if)\s(needed|required|necessary)|bila\sperlu)\b
    | \b(o\.?d|b\.?d|b\.?i\.?d|t\.?d\.?s|t\.?i\.?d|q\.?d\.?s|q\.?i\.?d|p\.?r\.?n|q\d+h|stat|nocte)\b
    | \b\d+/(7|52|12)\b

    # Medicines, by form or by the end of the name
    | \b(cream|ointment|lotion|gel|syrup|inhaler|insulin|injections?|(eye|ear|nose)\sdrops
        |tablets?|capsules?|antibiotics?|vaccin\w+|medic\w+|prescri\w+|ubat|paracetamol|aspirin)\b
    | \b\w+(cillin|mycin|cycline|floxacin|azole|sartan|olol|statin|dipine|formin|gliptin
        |traline|oxetine|profen|cortisone|solone|asone)\b
    | \b\w{3,}pril\b

    # Instructions
    | ^(plan:\s|rx:?\s)?(start|stop|continue|increase|decrease|reduce|take|apply|use|give|avoid
        |switch|change|advised?|order|arrange|repeat|rest)\b
    | \b(plan|treatment|management|rx):

    # Diagnosis
    | \b(likely|probabl[ey]|possibl[ey]|suspect\w*|diagnos\w+|impression|assessment|dx
        |consistent\swith|suggest\w*|mungkin|\w+itis)\b

    # Allergies and other risks
    | allerg | anaphyla | \bnkd?a\b | alahan | alergi
    | suicid | self[- ]harm | overdose | pregnan | breast-?fe

    # What happens next
    | \b(return|follow(ing)?[- ]?up|review|refer\w*|come\sback|see\s(a|the|your)\sdoctor|tca
        |hospital|emergency|urgent\w*|next\s(week|month|visit)|ordered|booked|arranged
        |datang\s(semula|balik)|rujuk\w*|susulan)\b
    """, re.IGNORECASE | re.VERBOSE)

SUMMARIZE = f"""
BEGIN
  ctx_doc.policy_gist('{POLICY}', :note, :summary, glevel => 'S', pov => 'GENERIC',
                      numparagraphs => 4, maxpercent => 40);
END;"""

CLASSIFY = f"""
SELECT PREDICTION({MODEL} USING :symptoms AS symptoms),
       PREDICTION_PROBABILITY({MODEL} USING :symptoms AS symptoms)
FROM dual"""

TRAIN = f"""
DECLARE
  settings dbms_data_mining.setting_list;
  inputs   dbms_data_mining_transform.transform_list;
BEGIN
  settings('ALGO_NAME') := 'ALGO_SUPPORT_VECTOR_MACHINES';
  settings('PREP_AUTO') := 'ON';
  settings('ODMS_TEXT_POLICY_NAME') := '{POLICY}';
  settings('ODMS_TEXT_MIN_DOCUMENTS') := '1';
  dbms_data_mining_transform.set_transform(
    inputs, 'symptoms', NULL, 'symptoms', NULL, 'TEXT(TOKEN_TYPE:STEM)');
  dbms_data_mining.create_model2(
    model_name => '{MODEL}', mining_function => 'CLASSIFICATION',
    data_query => 'SELECT id, symptoms, specialty FROM triage_examples',
    set_list => settings, case_id_column_name => 'ID',
    target_column_name => 'SPECIALTY', xform_list => inputs);
END;"""


class InDatabaseBackend:
    required_settings = ()

    def __init__(self, config):
        if not config["SQLALCHEMY_DATABASE_URI"].startswith("oracle"):
            raise ValueError("AI_BACKEND=oracle_database needs an Oracle DATABASE_URL.")
        self.model = "Oracle Text, inside the database"

    def complete(self, instructions, note):
        """Return the note's main sentences. The instructions are for language models only."""
        import oracledb

        with db.engine.connect() as connection, connection.connection.cursor() as cursor:
            result = cursor.var(oracledb.DB_TYPE_CLOB)
            cursor.execute(SUMMARIZE, note=note, summary=result)
            chosen = " ".join(((clob := result.getvalue()) and clob.read() or "").split())
        sentences = [" ".join(part.split()) for part in SENTENCE_END.split(note) if part.strip()]
        kept = [
            sentence for number, sentence in enumerate(sentences)
            if number == 0 or ALWAYS_KEEP.search(sentence) or was_chosen(sentence, chosen)
        ]
        summary = "\n".join(kept)
        if left_out := len(sentences) - len(kept):
            summary += f"\n\nLeft out: {left_out} sentence{'s' * (left_out > 1)} of the note."
        return summary

    def suggest_specialty(self, symptoms):
        """Return the most likely specialty and how sure the model is, from 0 to 1."""
        with db.engine.connect() as connection:
            row = connection.exec_driver_sql(CLASSIFY, {"symptoms": symptoms}).one()
        return row[0], row[1]


def was_chosen(sentence, chosen):
    """Oracle may end a sentence at "Dr.", so one chosen part keeps the whole sentence."""
    return any(part in chosen for part in re.split(r"(?<=[.!?]) ", sentence))


def read_examples():
    """Return (specialty, symptoms) pairs. A line in [brackets] starts a specialty."""
    pairs, specialty = [], None
    for line in EXAMPLES.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("["):
            specialty = line.strip("[]")
        elif line and not line.startswith("#"):
            pairs.append((specialty, line))
    return pairs


def train():
    """Build the classifier in the database, replacing an older one. Return the example count."""
    rows = [
        {"id": number, "specialty": specialty, "symptoms": symptoms}
        for number, (specialty, symptoms) in enumerate(read_examples(), start=1)
    ]
    with db.engine.connect() as connection:
        run = connection.exec_driver_sql
        if run("SELECT COUNT(*) FROM user_mining_models WHERE model_name = :m", {"m": MODEL}).scalar():
            run(f"BEGIN dbms_data_mining.drop_model('{MODEL}'); END;")
        if run("SELECT COUNT(*) FROM ctx_user_indexes WHERE idx_name = :p", {"p": POLICY}).scalar():
            run(f"BEGIN ctx_ddl.drop_policy('{POLICY}'); END;")
        run(f"BEGIN ctx_ddl.create_policy('{POLICY}'); END;")
        if run("SELECT COUNT(*) FROM user_tables WHERE table_name = 'TRIAGE_EXAMPLES'").scalar():
            run("DROP TABLE triage_examples")
        run(
            "CREATE TABLE triage_examples "
            "(id NUMBER PRIMARY KEY, specialty VARCHAR2(80), symptoms VARCHAR2(500))"
        )
        run("INSERT INTO triage_examples VALUES (:id, :specialty, :symptoms)", rows)
        connection.commit()
        run(TRAIN)
    return len(rows)
