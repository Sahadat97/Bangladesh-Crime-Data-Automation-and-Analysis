"""Unit names and column layout of the police crime-statistics table.

Kept dependency-free so the API and validation code can use it without
pulling in OpenCV/pdfplumber.
"""

UNITS = [
    "DMP", "CMP", "KMP", "RMP", "BMP", "SMP", "RPMP", "GMP",
    "Dhaka Range", "Mymensingh Range", "Chittagong Range", "Sylhet Range",
    "Khulna Range", "Barishal Range", "Rajshahi Range", "Rangpur Range",
    "Railway Range", "Total",
]

COLUMNS = [
    "unit_name", "dacoity", "robbery", "murder", "speedy_trial", "riot",
    "woman_child_repression", "kidnapping", "police_assault", "burglary",
    "theft", "other_cases", "r_arms_act", "r_explosive_act", "r_narcotics",
    "r_smuggling", "total_recovery_cases", "total_cases",
]
