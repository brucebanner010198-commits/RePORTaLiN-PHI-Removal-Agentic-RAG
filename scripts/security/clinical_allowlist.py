"""Clinical vocabulary allow-list for false-positive suppression in PHI detection.

This module provides a curated set of clinical / research phrases and terms
that are commonly mis-identified as person names by the two-word capitalized
pattern (``[A-Z][a-z]+ [A-Z][a-z]+``) or by Presidio's PERSON entity recognizer.

It also provides a lightweight name-likelihood check using curated sets of
common Indian and English first names.  This is NOT a full NER model — it is a
fast, deterministic, zero-dependency guard that catches the most frequent
false-positive patterns in clinical research datasets.

Design:
  * All sets are ``frozenset`` → O(1) lookup, compiled once at import time.
  * Case-normalized comparisons (lower-cased) to handle "Age Estimated",
    "age estimated", "AGE ESTIMATED", etc.
  * The allow-list is intentionally **broad** — it's cheaper to miss a rare
    real name (which will still be caught by Presidio NLP) than to destroy
    clinical data values.

Usage in ``phi_sanitizer.py`` / ``_redact_text()``:
  Before flagging a two-word match as PERSON_NAME, check
  ``is_clinical_phrase(match_text)`` → if True, skip it.

  For ambiguous cases, ``looks_like_real_name(match_text)`` returns True
  only if at least one word is a known first/last name in the curated lists.
"""

from __future__ import annotations

import re

__all__ = [
    "is_clinical_phrase",
    "is_clinical_free_text",
    "looks_like_real_name",
    "CLINICAL_PHRASES",
    "CLINICAL_SINGLE_WORDS",
    "COMMON_FIRST_NAMES_INDIAN",
    "COMMON_FIRST_NAMES_ENGLISH",
    "COMMON_FIRST_NAMES",
]

# ============================================================================
# Clinical / research phrases that look like two-word names
# ============================================================================
# Lowercase normalized.  Every entry matches ``[A-Z][a-z]+ [A-Z][a-z]+``.

CLINICAL_PHRASES: frozenset[str] = frozenset({
    # ── Age & estimation ──
    "age estimated",
    "age estimate",
    "age unknown",
    "age verified",
    "dose estimated",
    "doses estimated",

    # ── Status indicators ──
    "not done",
    "not applicable",
    "not available",
    "not collected",
    "not evaluable",
    "not examined",
    "not measured",
    "not observed",
    "not performed",
    "not reported",
    "not required",
    "not specified",
    "not started",
    "not tested",

    # ── Clinical outcomes ──
    "adverse event",
    "adverse events",
    "serious adverse",
    "treatment failure",
    "treatment success",
    "culture positive",
    "culture negative",
    "smear positive",
    "smear negative",
    "clinically significant",
    "clinically normal",
    "clinically abnormal",
    "drug resistant",
    "drug sensitive",
    "multi drug",

    # ── Study workflow ──
    "informed consent",
    "case report",
    "case number",
    "data entry",
    "data missing",
    "data query",
    "date unknown",
    "follow up",
    "lost follow",
    "screen failure",
    "screen fail",
    "study drug",
    "study visit",
    "study site",
    "study end",
    "study start",
    "visit date",
    "visit window",
    "end study",
    "source verified",
    "source document",
    "protocol deviation",
    "protocol violation",
    "protocol amendment",

    # ── Clinical observations ──
    "blood pressure",
    "blood glucose",
    "blood culture",
    "blood test",
    "body weight",
    "body mass",
    "body temperature",
    "chest ray",
    "heart rate",
    "lung function",
    "liver function",
    "kidney function",
    "renal function",
    "vital signs",
    "physical examination",
    "physical exam",
    "mental status",
    "weight gain",
    "weight loss",
    "bone marrow",
    "lymph node",
    "spinal cord",
    "brain stem",

    # ── Treatment / medication ──
    "oral medication",
    "standard care",
    "standard treatment",
    "previous treatment",
    "prior treatment",
    "prior medication",
    "current medication",
    "concomitant medication",
    "rescue medication",
    "first line",
    "second line",
    "third line",
    "intensive phase",
    "continuation phase",
    "treatment arm",
    "control arm",
    "placebo group",
    "active group",

    # ── Laboratory / diagnostics ──
    "rapid test",
    "test result",
    "test results",
    "lab result",
    "lab results",
    "sample collected",
    "specimen collected",
    "reference range",
    "normal range",
    "upper limit",
    "lower limit",

    # ── Yes/No style (sometimes appear as capitalized) ──
    "yes known",
    "not known",

    # ── TB-specific (Indo-VAP study context) ──
    "pulmonary tuberculosis",
    "extra pulmonary",
    "sputum smear",
    "sputum culture",
    "acid fast",
    "directly observed",
    "treatment outcome",
    "treatment completed",
    "treatment default",
    "category one",
    "category two",
    "rifampicin resistant",
    "isoniazid resistant",
    "contact tracing",
    "household contact",

    # ── HIV-related ──
    "viral load",
    "immune reconstitution",
    "opportunistic infection",

    # ── Indian geography / administration that might be two words ──
    # (These are locations, not names — though some like "New Delhi" are caught
    # by LOCATION recognizers, smaller panchayat/block names might slip through)
    "primary health",
    "health center",
    "health centre",
    "health post",
    "sub centre",
    "sub center",
    "district hospital",
    "general hospital",
    "medical college",
    "medical officer",
    "field worker",
    "community health",
    "community worker",
    "rural health",
    "urban health",

    # ── Misc clinical ──
    "informed refusal",
    "voluntary withdrawal",
    "subject withdrawn",
    "patient withdrawn",
    "death reported",
    "date reported",

    # ── Indian clinical idiom for death ──
    # "Expired" means "died" in Indian clinical usage.  These phrases appear
    # frequently in free-text comment fields (FUA_CNTCNDSP, TC_NOCARDSP, etc.)
    # and must NOT be flagged as PHI.
    # Common misspellings of "patient" in CRF free-text: patent, patiant,
    # pateint, paitent, ptient, etc.
    "patient expired",
    "participant expired",
    "patent expired",       # common misspelling of "patient expired"
    "patiant expired",      # common misspelling
    "pateint expired",      # common misspelling
    "paitent expired",      # common misspelling
    "pt expired",           # abbreviation
    "subject expired",
    "patient expird",       # misspelling of "expired"
    "patent expird",        # double misspelling
    "patient expierd",      # misspelling of "expired"
    "patent expierd",       # double misspelling

    "date received",
    "date recorded",
    "date collected",
    "date performed",
    "date verified",
    "date completed",
    "form completed",
})


# ============================================================================
# Single clinical words that should never be a first-name match
# ============================================================================
# When we see "Age Estimated" → split into ["Age", "Estimated"]
# If *both* tokens are in this set, it's definitely not a name.
# If *one* token is in this set and the other is NOT in the name lists,
# we err on the side of NOT flagging it.

CLINICAL_SINGLE_WORDS: frozenset[str] = frozenset({
    # Common clinical/study adjectives & nouns (lowercase)
    "abnormal", "absent", "abstracted", "acute", "administered", "adverse",
    "age", "alive", "allergic", "amended", "analysis", "annual", "anterior",
    "applicable", "approved", "approximately", "assessed", "assessment",
    "assigned", "asymptomatic", "available",
    "baseline", "bilateral", "biological", "biopsy", "birth", "blood",
    "body", "bone", "breast",
    "calculated", "cardiac", "care", "case", "category", "cause",
    "center", "centre", "change", "changed", "chest", "child", "chronic",
    "classification", "clinical", "clinically", "code", "collected",
    "collection", "combined", "community", "comparative", "complete",
    "completed", "completion", "complication", "complications", "compound",
    "conducted", "confirmed", "congenital", "consent", "conservative",
    "contact", "continuation", "continued", "control", "converted",
    "corrected", "count", "criteria", "culture", "current", "cycle",
    "daily", "data", "date", "day", "days", "death", "deceased", "default",
    "delayed", "delivered", "delivery", "department", "detected",
    "determination", "determined", "deviation", "diagnosis", "diagnostic",
    "dialysis", "died", "differential", "directly", "discharge",
    "discontinued", "disease", "disorder", "district", "document", "done",
    "dose", "doses", "drug", "duration",
    "early", "effective", "eligible", "eliminated", "emergency",
    "employed", "end", "enrolled", "enrollment", "entry", "episode",
    "error", "estimate", "estimated", "estimation", "evaluated",
    "evaluation", "evaluable", "event", "events", "examination",
    "examined", "excluded", "exclusion", "expected", "expired",
    "expird", "expierd",
    "exposure", "extended", "extra", "extreme",
    "facility", "failure", "fast", "fatal", "female", "field", "final",
    "finding", "findings", "first", "follow", "form", "formula",
    "frequency", "full", "function",
    "gained", "general", "genetic", "global", "glucose", "good", "grade",
    "group", "growth",
    "health", "heart", "height", "hepatic", "high", "history",
    "hospital", "hospitalized", "household", "human",
    "illness", "immune", "immunization", "important", "improved",
    "incident", "inclusion", "incomplete", "index", "indicated",
    "indicator", "indirect", "individual", "infant", "infection",
    "infectious", "informed", "initial", "initiated", "injection",
    "inpatient", "institutional", "intensive", "interim", "intermediate",
    "intervention", "interview", "investigated", "investigation",
    "isolated", "isoniazid",
    "kidney", "known",
    "lab", "laboratory", "last", "lateral", "left", "length", "lesion",
    "level", "limit", "line", "liver", "load", "local", "location",
    "long", "loss", "lost", "low", "lower", "lumbar", "lung", "lymph",
    "major", "male", "management", "manual", "marrow", "mass",
    "material", "measured", "measurement", "mechanism", "medical",
    "medication", "medicine", "mental", "method", "mild", "minimum",
    "missing", "moderate", "modified", "monitoring", "monthly", "mouth",
    "multi", "multiple", "muscle",
    "national", "natural", "negative", "neonatal", "new", "next", "node",
    "none", "normal", "not", "noted", "number",
    "observation", "observed", "obtained", "occurred", "occurrence",
    "officer", "ongoing", "onset", "operated", "operation", "oral",
    "order", "original", "other", "outcome", "outpatient", "overall",
    "oxygen",
    "pain", "parameter", "participant", "past", "path", "patent", "patiant",
    "pateint", "paitent", "patient",
    "pediatric", "pending", "performed", "period", "peripheral",
    "permanent", "personal", "phase", "physical", "physician", "placebo",
    "plan", "plasma", "point", "poor", "positive", "possible", "post",
    "posterior", "potential", "pre", "pregnancy", "pregnant", "preliminary",
    "prescribed", "present", "pressure", "previous", "previously",
    "primary", "prior", "probable", "procedure", "process", "program",
    "progressive", "prolonged", "prophylactic", "prophylaxis", "protocol",
    "provided", "provider", "provisional", "pulmonary",
    "quality", "quantity", "query",
    "random", "randomized", "range", "rapid", "rate", "ratio", "ray",
    "reaction", "received", "recent", "record", "recorded", "recovered",
    "recovery", "recurrence", "recurrent", "reduced", "reference",
    "referred", "refusal", "regimen", "region", "registered", "regular",
    "related", "relationship", "relative", "released", "relevant",
    "renal", "repeat", "report", "reported", "reporting", "required",
    "rescue", "research", "resistant", "resolved", "respiratory",
    "response", "result", "results", "resumed", "review", "reviewed",
    "right", "risk", "round", "routine", "rule", "rural",
    "safety", "sample", "scheduled", "score", "screen", "screening",
    "second", "section", "selected", "sensitive", "serious", "serum",
    "service", "session", "severe", "sex", "sign", "signed", "significant",
    "single", "site", "smear", "social", "source", "specimen", "spinal",
    "sputum", "stable", "staff", "stage", "standard", "start", "started",
    "status", "stem", "stopped", "study", "sub", "subject",
    "substantial", "success", "sufficient", "supplement", "supplemental",
    "surgery", "surgical", "suspected", "symptom", "symptoms", "system",
    "table", "target", "temperature", "terminated", "test", "tested",
    "testing", "therapy", "third", "tissue", "total", "tracing",
    "transfer", "transferred", "treatment", "trial", "type",
    "ulcer", "unable", "unavailable", "unchanged", "unconfirmed",
    "undergone", "unit", "unknown", "unrelated", "upper", "urban", "urine",
    "valid", "validated", "value", "variable", "verified", "version",
    "viral", "visit", "visual", "vital", "volume", "voluntary",
    "ward", "week", "weekly", "weight", "whole", "window", "withdrawn",
    "withdrawal", "worker", "wound",
    "year", "yearly",
    "zone",
})


# ============================================================================
# Common Indian first names (curated — top ~500 across regions/genders)
# ============================================================================
# Sources: Census of India name frequency, Indian baby name databases, and
# common South-Indian names relevant to Tamil Nadu/Puducherry study sites.
# Lowercase normalized.

COMMON_FIRST_NAMES_INDIAN: frozenset[str] = frozenset({
    # Male — North India
    "aarav", "abhay", "abhishek", "aditya", "ajay", "ajit", "akash", "akhil",
    "akshat", "alok", "aman", "amarjeet", "amitabh", "amit", "amol", "anand",
    "aniket", "anil", "ankit", "ankur", "anoop", "anshul", "anuj", "anup",
    "aravind", "arjun", "arnav", "arun", "ashish", "ashok", "ashwin", "atul",
    "avnish", "ayush",
    "bala", "balaji", "bankim", "bhanu", "bharat", "bhaskar", "bhavesh",
    "bikram", "bimal", "binod", "bipin", "birendra", "bishnu",
    "chandan", "chandra", "chirag",
    "daya", "deepak", "deepesh", "dev", "devendra", "dhananjay", "dheeraj",
    "dhruv", "dilip", "dinesh", "dipak",
    "gaurav", "gautam", "girish", "gopal", "govind", "gyan",
    "hari", "harish", "hemant", "himanshu", "hitesh",
    "indra", "ishaan",
    "jagdish", "jai", "jatin", "jitendra", "joginder", "jugal",
    "kailash", "kamal", "kapil", "karan", "karthik", "kartik", "kishore",
    "krishan", "krishna", "kumar", "kundan", "kunal",
    "lakshman", "lalit", "lokesh",
    "madhav", "mahesh", "manoj", "manish", "mohit", "mohan", "mukesh",
    "mukul", "munish", "murali", "murthy",
    "nagendra", "nagesh", "naresh", "narayan", "naren", "naveen", "neeraj",
    "nikhil", "nilesh", "nishant", "nitesh", "nitin",
    "om", "omkar",
    "pankaj", "paresh", "pavan", "pradeep", "prakash", "pramod", "pranav",
    "prashant", "pratap", "pratik", "praveen", "prem", "puneet", "pushkar",
    "raghav", "rahul", "raj", "rajat", "rajendra", "rajesh", "rajiv",
    "rakesh", "ram", "ramesh", "raman", "ranjit", "ravi", "ritesh", "rohit",
    "sachin", "sahil", "sajan", "sameer", "sandeep", "sanjay", "sanjiv",
    "santosh", "satish", "satya", "saurabh", "shailesh", "sharad", "shiv",
    "shivam", "shubham", "siddharth", "somesh", "subhash", "sudhir", "sunil",
    "suraj", "suresh", "surya", "sushil",
    "tarun", "teja", "trilok", "tushar",
    "umesh", "uttam",
    "vaibhav", "varun", "venkat", "vijay", "vikash", "vikram", "vinay",
    "vineet", "vinod", "vipin", "virender", "vishnu", "vivek",
    "yash", "yogesh",

    # Male — South India (Tamil / Telugu / Kannada / Malayalam)
    "anbu", "arumugam", "ayyappan",
    "balachander", "bharathi",
    "chidambaram", "chinnaswamy",
    "durai", "duraiswamy",
    "elango", "ezhil",
    "ganesh", "ganesan", "govindaraj", "gurumurthy",
    "ilango",
    "jagan", "jayaraman", "jayavel",
    "kalyan", "kamalakannan", "kannan", "karthikeyan", "karunanidhi",
    "kathirvel", "kumaran",
    "loganathan",
    "mani", "manikandan", "murugan", "murugesan", "muthu", "muthukumar",
    "muruganandham",
    "nagaraj", "nandakumar", "natarajan",
    "palani", "pandian", "parthasarathy", "perumal", "prabhu",
    "prabhakar", "prabu",
    "rajan", "rajkumar", "ramachandran", "ramalingam", "ranganathan",
    "ravichandran", "ravikumar",
    "sakthivel", "saravanan", "selvam", "selvaraj", "senthil",
    "senthilkumar", "shankar", "shanmugam", "sivaraj", "sivakumar",
    "somasundaram", "sridhar", "srinivas", "srinivasan", "subramanian",
    "sundaram", "sundaresan",
    "thangaraj", "thangavel", "thirunavukkarasu",
    "velu", "velmurugan", "venkatesh", "venkatesan",

    # Female — all regions
    "aishwarya", "akshaya", "amala", "ambika", "amita", "ammu", "ananya",
    "anu", "anuradha", "aparna", "archana", "aruna", "asha", "ashwini",
    "bhavana", "bhavani", "bindu",
    "chitra", "chithra",
    "deepa", "deepika", "devi", "devika", "dhanalakshmi", "divya",
    "durga",
    "geetha", "gita", "gomathi",
    "hema", "hima",
    "indira", "isha",
    "jaya", "jayalakshmi", "jayanthi", "jayashree", "jyoti", "jyotsna",
    "kala", "kamala", "kanchana", "kavitha", "kavya", "keerthi", "kirthika",
    "komal", "kumari",
    "lakshmi", "lalitha", "lata", "latha", "lavanya", "laxmi", "leela",
    "madhu", "madhuri", "malathi", "malini", "mamta", "mangala", "manju",
    "meena", "meenakshi", "megha", "menaka", "mohana", "mythili",
    "nalini", "nandini", "narmada", "neelam", "neeta", "nirmala", "nisha",
    "nithya",
    "padma", "pallavi", "parvathi", "pavithra", "pooja", "poonkodi",
    "preethi", "preeti", "priya", "priyanka", "pushpa",
    "radha", "rajeshwari", "rajlakshmi", "ramya", "rani", "ranjani",
    "rathika", "rekha", "renuka", "revathi", "rohini", "roja", "rukmini",
    "rupali",
    "sandhya", "sangeetha", "saraswathi", "saroja", "sasikala", "savithri",
    "selvi", "shanthi", "sharmila", "sheela", "shobha", "shruthi",
    "sita", "smitha", "sneha", "sowmya", "subha", "suganya", "suguna",
    "sulochana", "sumathi", "sunita", "suprabha", "supriya",
    "susheela", "sushma", "swathi", "sweta",
    "tara", "thangam", "tulasi",
    "uma", "usha",
    "vaishnavi", "vaishali", "vasanthi", "vasuki", "vidya", "vijaya",
    "vimala", "vinitha",
})

# ============================================================================
# Common English first names (curated — top ~300 US/UK Census)
# ============================================================================
# These are the most frequent English first names that would appear in
# a multi-site clinical study with US/UK/Australian investigators.

COMMON_FIRST_NAMES_ENGLISH: frozenset[str] = frozenset({
    # Male
    "aaron", "adam", "adrian", "alan", "albert", "alexander", "alfred",
    "allen", "andrew", "anthony", "arthur", "austin",
    "barry", "benjamin", "billy", "bobby", "bradley", "brandon", "brian",
    "bruce", "bryan",
    "calvin", "carl", "carlos", "charles", "chris", "christian",
    "christopher", "clarence", "clifford", "clyde", "corey", "craig",
    "dale", "dan", "daniel", "danny", "darren", "daryl", "david", "dean",
    "dennis", "derek", "desmond", "devon", "donald", "douglas", "duane",
    "dustin", "dylan",
    "earl", "eddie", "edgar", "edmund", "edward", "edwin", "eli", "elijah",
    "elliot", "eric", "ernest", "eugene", "evan",
    "francis", "frank", "franklin", "fred", "frederick",
    "gabriel", "gary", "gavin", "gene", "george", "gerald", "gilbert",
    "glen", "gordon", "graham", "grant", "greg", "gregory", "guy",
    "harold", "harry", "harvey", "hector", "henry", "herbert", "herman",
    "howard", "hugh", "hugo", "hunter",
    "ian", "ivan",
    "jack", "jacob", "jake", "james", "jamie", "jared", "jason", "jay",
    "jeff", "jeffrey", "jeremy", "jerry", "jesse", "jimmy", "joel",
    "john", "johnny", "jonathan", "jordan", "jose", "joseph", "joshua",
    "juan", "julian", "justin",
    "karl", "keith", "kenneth", "kevin", "kirk", "kurt", "kyle",
    "lance", "larry", "lawrence", "lee", "leon", "leonard", "leroy",
    "leslie", "lester", "lewis", "lloyd", "logan", "louis", "lucas",
    "luke", "luther",
    "malcolm", "marc", "marcus", "mario", "mark", "marshall", "martin",
    "marvin", "mason", "mathew", "matthew", "maurice", "max", "maxwell",
    "melvin", "michael", "miles", "mitchell", "morris", "murray",
    "nathan", "neil", "nelson", "nicholas", "nigel", "noah", "noel",
    "norman",
    "oliver", "omar", "oscar", "owen",
    "patrick", "paul", "pedro", "perry", "peter", "philip", "phillip",
    "preston",
    "quentin", "quincy",
    "ralph", "ramon", "randall", "randy", "ray", "raymond", "reginald",
    "rex", "richard", "rick", "ricky", "robert", "robin", "rodney",
    "roger", "roland", "ronald", "ross", "roy", "ruben", "russell", "ryan",
    "samuel", "scott", "sean", "seth", "shane", "shaun", "simon",
    "spencer", "stanley", "stephen", "steve", "steven", "stewart", "stuart",
    "ted", "terence", "terry", "theodore", "thomas", "timothy", "todd",
    "tony", "travis", "trevor", "troy", "tyler",
    "vernon", "victor", "vincent", "virgil",
    "wallace", "walter", "warren", "wayne", "wendell", "wesley", "william",
    "willie", "winston", "wyatt",
    "xavier",
    "zachary",

    # Female
    "abigail", "adrienne", "agnes", "alice", "alicia", "alison", "amanda",
    "amber", "amy", "andrea", "angela", "anita", "ann", "anna", "anne",
    "annette", "april", "audrey", "autumn",
    "barbara", "beatrice", "becky", "belinda", "bernadette", "beth",
    "betty", "beverly", "bonnie", "brenda", "bridget", "brittany",
    "caitlin", "candice", "carla", "carmen", "carol", "caroline",
    "carolyn", "catherine", "cathy", "cecilia", "charlotte", "cheryl",
    "christina", "christine", "cindy", "claire", "clara", "claudia",
    "colleen", "connie", "constance", "courtney", "crystal", "cynthia",
    "daisy", "dana", "danielle", "darlene", "dawn", "debbie", "deborah",
    "debra", "denise", "diana", "diane", "dolores", "donna", "dora",
    "doris", "dorothy",
    "edith", "eileen", "elaine", "eleanor", "elena", "elizabeth", "ella",
    "ellen", "emily", "emma", "erica", "erin", "esther", "ethel", "eva",
    "evelyn",
    "faith", "felicia", "florence", "frances", "francine",
    "gail", "genevieve", "geraldine", "gertrude", "gina", "gladys",
    "glenda", "gloria", "grace",
    "hannah", "harriet", "hazel", "heather", "heidi", "helen", "holly",
    "ida", "irene", "iris", "isabel", "ivy",
    "jacqueline", "janice", "jean", "jeanette", "jennifer", "jenny",
    "jessica", "jill", "joan", "joanne", "jocelyn", "jodie", "jolene",
    "josephine", "joy", "joyce", "judith", "judy", "julia", "julie",
    "june", "justine",
    "karen", "kate", "katherine", "kathleen", "kathryn", "kathy", "katie",
    "kayla", "kelly", "kendra", "kerri", "kerry", "kim", "kimberly",
    "kristen", "kristin", "kristina",
    "laura", "lauren", "leah", "leigh", "lena", "lillian",
    "lily", "linda", "lisa", "lois", "loretta", "lori", "lorraine",
    "louise", "lucia", "lucy", "lydia", "lynn",
    "mabel", "madison", "marcia", "margaret", "maria", "marian",
    "marilyn", "marina", "marjorie", "marlene", "martha", "mary",
    "maureen", "maxine", "megan", "melanie", "melissa", "melody",
    "mercedes", "meredith", "michelle", "mildred", "mindy", "miriam",
    "molly", "monica", "muriel", "myrna", "myrtle",
    "nadine", "nancy", "naomi", "natalie", "natasha", "nellie", "nicole",
    "nina", "nora", "norma",
    "olga", "olivia",
    "pamela", "patricia", "paula", "pauline", "pearl", "peggy", "penny",
    "phyllis", "polly", "priscilla",
    "rachel", "ramona", "rebecca", "regina", "renee", "rhonda", "rita",
    "roberta", "rochelle", "rosa", "rosalie", "rose", "rosemary",
    "roxanne", "ruby", "ruth",
    "sabrina", "sally", "samantha", "sandra", "sara", "sarah", "shannon",
    "sharon", "sheila", "shelley", "sherry", "shirley", "silvia",
    "sophia", "stacey", "stella", "stephanie", "sue", "susan", "suzanne",
    "sylvia",
    "tamara", "tammy", "tanya", "teresa", "theresa", "tiffany", "tina",
    "toni", "tracey", "tracy",
    "ursula",
    "valerie", "vanessa", "vera", "verna", "veronica", "vicki",
    "victoria", "viola", "violet", "virginia", "vivian",
    "wanda", "wendy", "wilma",
    "yolanda", "yvette", "yvonne",
})


# ============================================================================
# Combined name sets
# ============================================================================

COMMON_FIRST_NAMES: frozenset[str] = COMMON_FIRST_NAMES_INDIAN | COMMON_FIRST_NAMES_ENGLISH

# ============================================================================
# Common last names (Indian + English) for stronger name confirmation
# ============================================================================

COMMON_LAST_NAMES: frozenset[str] = frozenset({
    # Indian
    "agarwal", "aggarwal", "ahuja", "anand", "arora", "bahl", "bajaj",
    "banerjee", "basu", "bhagat", "bhalla", "bhandari", "bharadwaj",
    "bhardwaj", "bhat", "bhatt", "bhattacharya", "bhattacharyya",
    "biswas", "bose", "chakraborty", "chand", "chandra", "chatterjee",
    "chaturvedi", "chaudhary", "chaudhuri", "chauhan", "chopra",
    "choudhury", "das", "dasgupta", "desai", "deshmukh", "deshpande",
    "dey", "dhawan", "dixit", "dubey", "dutta",
    "gaur", "ghosh", "gill", "goel", "gokhale", "goswami", "goud",
    "grewal", "grover", "guha", "gulati", "gupta",
    "hegde",
    "iyer",
    "jain", "jaiswal", "jha", "jogi", "joshi",
    "kamath", "kapoor", "kapur", "kar", "kashyap", "kataria", "kaul",
    "kaur", "khanna", "khatri", "kohli", "kulkarni", "kumar", "kumari",
    "lal",
    "mahajan", "mahal", "mahapatra", "majumdar", "malakar", "malik",
    "malhotra", "manchanda", "mani", "mehta", "menon", "mishra", "misra",
    "mitra", "mohan", "mohanty", "mukherjee", "mukherji", "murthy",
    "nagar", "naidu", "nair", "nanda", "narang", "narayan", "nath",
    "nayak", "negi",
    "padmanabhan", "pal", "panda", "pandey", "pandit", "parekh",
    "parmar", "patel", "pathak", "patil", "patnaik", "pillai",
    "pradhan", "prasad", "purohit",
    "raghavan", "rajan", "rajput", "ram", "ramachandran", "raman",
    "ramaswamy", "rana", "rangan", "ranganathan", "rao", "rastogi",
    "rathore", "rathod", "raut", "rawat", "ray", "reddy",
    "sahai", "saha", "sahni", "saini", "sarkar", "saxena", "sen",
    "sethi", "seth", "shah", "shaikh", "shankar", "sharma", "shastri",
    "sheth", "shinde", "shukla", "singh", "sinha", "soni", "srivastava",
    "subramaniam", "subramanian", "sundaram",
    "tandon", "thakur", "tiwari", "tripathi", "trivedi",
    "upadhyay", "upadhyaya",
    "varma", "vashisht", "vats", "verma", "vyas",
    "yadav",

    # English / Western
    "adams", "allen", "anderson", "baker", "barnes", "bell", "bennett",
    "brown", "butler", "campbell", "carter", "clark", "clarke", "cole",
    "collins", "cook", "cooper", "cox", "crawford", "cross",
    "davis", "dawson", "dean", "dixon", "douglas", "dunn",
    "edwards", "elliott", "ellis", "evans",
    "fisher", "fletcher", "ford", "foster", "fox", "freeman",
    "garcia", "gibson", "graham", "grant", "gray", "green", "griffith",
    "hall", "hamilton", "harris", "harrison", "harvey", "henderson",
    "henry", "hill", "holland", "holmes", "howard", "hudson", "hughes",
    "hunt", "hunter",
    "jackson", "james", "jenkins", "johnson", "jones", "jordan",
    "kelly", "kennedy", "king", "knight",
    "lane", "lawrence", "lee", "lewis", "lloyd", "long", "lucas", "lynch",
    "marshall", "martin", "mason", "matthews", "mcdonald", "mcgregor",
    "miller", "mills", "mitchell", "moore", "morgan", "morris",
    "morrison", "murphy", "murray",
    "nelson", "newman", "nichols", "nixon", "norris",
    "obrien", "oliver", "owen", "owens",
    "palmer", "parker", "patterson", "pearson", "perry", "peters",
    "phillips", "porter", "powell", "price",
    "quinn",
    "reed", "reid", "reynolds", "rice", "richards", "richardson",
    "roberts", "robertson", "robinson", "rogers", "rose", "ross",
    "russell", "ryan",
    "sanders", "scott", "shaw", "simpson", "smith", "spencer",
    "stevens", "stewart", "stone", "sullivan",
    "taylor", "thomas", "thompson", "thomson", "turner",
    "walker", "wallace", "walsh", "ward", "warren", "watson", "webb",
    "wells", "west", "white", "williams", "wilson", "wood", "wright",
    "young",
})


# ============================================================================
# Public API
# ============================================================================


def is_clinical_phrase(text: str) -> bool:
    """Return True if *text* is a known clinical/research phrase.

    Checks both the exact phrase (lowered) against ``CLINICAL_PHRASES`` and
    whether *all* whitespace-separated tokens are clinical single words.
    """
    lowered = text.strip().lower()

    # 1) Exact match against curated phrase list
    if lowered in CLINICAL_PHRASES:
        return True

    # 2) All tokens are clinical vocabulary (e.g. "Treatment Completed" not in
    #    the phrase list but both words are clinical)
    tokens = lowered.split()
    return len(tokens) >= 2 and all(t in CLINICAL_SINGLE_WORDS for t in tokens)


# ---------------------------------------------------------------------------
# Context-aware clinical free-text patterns
# ---------------------------------------------------------------------------
# Indian clinical data uses "expired" (and misspellings) to mean "died".
# Free-text comment fields contain phrases like:
#   "PATIENT EXPIRED", "PATENT EXPIRED", "PT EXPIRED",
#   "EXPIRED ON 29/09/18", "PARTICIPANT EXPIRED", etc.
#
# Real-world CRF data also contains frequent typos of "patient" such as
# "PATENT", "PATIANT", "PATEINT", "PAITENT", "PTIENT", etc.
# And misspellings of "expired" such as "EXPIRD", "EXPIERD", "EXPRIED".
#
# These are NOT PHI but the regex sweep can corrupt them (e.g. the date
# portion after "EXPIRED ON" matched the old INDIAN_PIN pattern).
#
# The patterns below detect entire clinical free-text strings that should
# be passed through the regex sweep *without modification*.

# Common misspellings of "patient" seen in Indian CRF data
_PATIENT_VARIANTS = r"(?:pat[ie]{0,2}[aie]?nt|paitent|ptient|pt|participant|subject)"

# Common misspellings of "expired" / "expire"
_EXPIRED_VARIANTS = r"exp(?:i(?:re?|er)|ri)(?:d|ed)?"

_CLINICAL_FREE_TEXT_PATTERNS: list[re.Pattern[str]] = [
    # "expired" (and typos) alone or preceded by patient/pt/subject etc.
    # Handles: EXPIRED, PATIENT EXPIRED, PATENT EXPIRED, PT EXPIRED,
    #          PARTICIPANT EXPIRED, PATIANT EXPIRED, PATEINT EXPIRD, etc.
    re.compile(
        rf"^(?:.*\s)?(?:{_PATIENT_VARIANTS}\s+)?{_EXPIRED_VARIANTS}\s*$",
        re.I,
    ),

    # "expired on <date>" — death date notation, any date format after "on"
    # Handles: EXPIRED ON 29/09/18, PATENT EXPIRD ON: 5.07.17, etc.
    re.compile(
        rf"^(?:.*\s)?(?:{_PATIENT_VARIANTS}\s+)?{_EXPIRED_VARIANTS}\s+on\b",
        re.I,
    ),

    # "died" / "death" patterns — similar clinical status notations
    re.compile(r"^(?:.*\s)?(?:died|death)\s*(?:on|at|in|due)?\b", re.I),

    # DOTS card handover + expired — compound clinical note
    re.compile(rf"(?:dots|card|handover|transfer)\b.*\b{_EXPIRED_VARIANTS}", re.I),

    # Bare "expired" or misspellings as the complete value
    re.compile(rf"^\s*{_EXPIRED_VARIANTS}\s*$", re.I),
]


def is_clinical_free_text(text: str) -> bool:
    """Return True if the entire free-text value is a clinical notation.

    Unlike :func:`is_clinical_phrase` (which checks two-word name-like
    matches), this function checks whether an **entire field value** is
    recognizable clinical free-text that should not be altered by the
    regex / Presidio sweep.

    This is context-aware and handles:
      * Correct spellings (e.g. "PATIENT EXPIRED")
      * Spelling errors in "patient" (e.g. "PATENT EXPIRED", "PATIANT EXPIRED",
        "PATEINT EXPIRED", "PAITENT EXPIRED")
      * Spelling errors in "expired" (e.g. "PATIENT EXPIRD", "PATENT EXPIERD",
        "PT EXPRIED")
      * Abbreviations (e.g. "PT EXPIRED")
      * Compound notes (e.g. "DOTS CARD HANDOVER TO STS PT EXPIRED")
      * Death date notations (e.g. "EXPIRED ON 29/09/18")

    Returns:
        True if the text matches a known clinical free-text pattern.
    """
    stripped = text.strip()
    if not stripped:
        return False
    return any(pat.search(stripped) for pat in _CLINICAL_FREE_TEXT_PATTERNS)


def looks_like_real_name(text: str) -> bool:
    """Return True if *text* looks like a real person name.

    A two-word capitalized string is considered a likely real name if:
      - At least one token is a known first name (Indian or English), OR
      - At least one token is a known last name

    AND:
      - The string is NOT a clinical phrase (checked first by caller)

    This is intentionally lenient — it's a supporting signal, not a sole
    decision maker.  The sanitizer uses this as:
      if is_clinical_phrase(match) → skip
      elif looks_like_real_name(match) → flag as PERSON_NAME
      else → skip (ambiguous, err on side of keeping data)
    """
    tokens = [t.lower() for t in text.strip().split()]
    if not tokens:
        return False

    has_first = any(t in COMMON_FIRST_NAMES for t in tokens)
    has_last = any(t in COMMON_LAST_NAMES for t in tokens)

    return has_first or has_last
