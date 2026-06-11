"""Default filter patterns used by exporters and settings.

These are extracted from settings.py to keep the dataclass readable.
Patterns can be overridden via environment variables or a YAML config file.
"""

# Oncology keyword filter — matches tumour/cancer-related terms in both
# Chinese and English.  Used when export_oncology_only = True.
ONCOLOGY_KEYWORD_PATTERN = (
    r"癌|肿瘤|瘤|白血病|淋巴瘤|骨髓瘤|黑色素瘤|肉瘤|实体瘤|恶性|晚期|转移性|"
    r"cancer|tumou?r|oncology|carcinoma|melanoma|lymphoma|leuk(?:a)?emia|"
    r"myeloma|sarcoma|neoplasm|malignan|metastatic|solid tumor|nsclc|sclc|"
    r"glioblastoma|glioma|hepatocellular|urothelial|renal cell|multiple myeloma"
)

# Equivalence trial pattern — excludes BE/bioequivalence studies.
EQUIVALENCE_TRIAL_PATTERN = (
    r"等效|生物等效|一致性评价|bioequivalence|bio-equivalence|"
    r"therapeutic equivalence|equivalence study|be study|pk equivalence"
)

# Traditional Chinese medicine pattern — excludes TCM/herbal programs.
TRADITIONAL_CHINESE_MEDICINE_PATTERN = (
    r"中药|中成药|中医|中医药|汤剂|方剂|颗粒剂|丸剂|散剂|针灸|草药|藏药|蒙药|苗药|"
    r"herbal|botanical|traditional chinese medicine|tcm"
)

# Pharma sponsor include — keeps only pharma/biotech organizations.
PHARMA_SPONSOR_INCLUDE_PATTERN = (
    r"pharma|pharmaceutical|pharmaceuticals|therapeutics|biotech|bio|biosciences|"
    r"biologics|biomedical|bioengineering|cell|gene|genomics|lifescience|life science|"
    r"(?<![A-Za-z])inc\.?(?![A-Za-z])|(?<![A-Za-z])corp\.?(?![A-Za-z])|corporation|company|\bco\.?\b|limited|"
    r"(?<![A-Za-z])ltd\.?(?![A-Za-z])|(?<![A-Za-z])llc(?![A-Za-z])|(?<![A-Za-z])llp(?![A-Za-z])|gmbh|"
    r"(?<![A-Za-z])ag(?![A-Za-z])|(?<![A-Za-z])s\.?a\.?(?![A-Za-z])|(?<![A-Za-z])sas(?![A-Za-z])|"
    r"(?<![A-Za-z])bv(?![A-Za-z])|(?<![A-Za-z])nv(?![A-Za-z])|(?<![A-Za-z])plc(?![A-Za-z])|"
    r"ҩ|药业|制药|医药|生物|生物医药|生物技术|细胞|基因|新药|研发|"
    r"药物|技术有限公司|研发有限公司|医药有限公司|药业有限公司|制药有限公司|有限公司|投资|有限责任公司|股份有限公司"
)

# Pharma sponsor exclude — removes academic/hospital/non-profit sponsors.
PHARMA_SPONSOR_EXCLUDE_PATTERN = (
    r"university|universidad|college|school|academy|hospital|medical center|medical centre|centre\b|"
    r"\bclinic\b|clinical center|research center|research centre|institute|foundation|organization|organisation|consortium|alliance|alianza|"
    r"fundacio|fundacion|fundación|ministry|nyu|langone|"
    r"faculty|department|laboratory|lab\b|nhs|universit\w*|hospitalier|hopit|"
    r"institut|istituto|centre hospital|cancer center|cancer centre|medical school|medisch|centrum|hochschule|"
    r"ricerca clinica|gruppo oncologico|azienda socio sanitaria|sanitaria|territoriale|spedali civili|"
    r"ospedal\w*|azienda ospedal\w*|cisss|ciusss|yhtymae|yhtyma|大学|学院|学校|医院|医学院|附属|诊所|"
    r"研究所|研究院|中心|中心医院|卫生院"
)