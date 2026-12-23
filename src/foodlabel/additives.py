"""Names behind the INS and E numbers most often printed on Indian packs."""

ADDITIVES = {
    "100": "curcumin (turmeric colour)", "101": "riboflavin", "102": "tartrazine", "104": "quinoline yellow",
    "110": "sunset yellow", "120": "carmine", "122": "carmoisine", "124": "ponceau 4R", "127": "erythrosine",
    "129": "allura red", "132": "indigotine", "133": "brilliant blue", "140": "chlorophyll",
    "141": "copper chlorophyll", "150": "caramel colour", "150a": "plain caramel",
    "150b": "sulphite caramel", "150c": "ammonia caramel", "150d": "sulphite ammonia caramel",
    "160a": "beta-carotene", "160b": "annatto", "160c": "paprika extract", "162": "beetroot red",
    "163": "anthocyanins", "170": "calcium carbonate", "171": "titanium dioxide", "172": "iron oxides",
    "200": "sorbic acid", "202": "potassium sorbate", "211": "sodium benzoate", "212": "potassium benzoate",
    "216": "propyl paraben", "218": "methyl paraben", "220": "sulphur dioxide", "221": "sodium sulphite",
    "222": "sodium bisulphite", "223": "sodium metabisulphite", "224": "potassium metabisulphite",
    "225": "potassium sulphite", "226": "calcium sulphite", "227": "calcium bisulphite",
    "228": "potassium bisulphite", "234": "nisin", "235": "natamycin", "250": "sodium nitrite",
    "251": "sodium nitrate", "260": "acetic acid", "262": "sodium acetate", "270": "lactic acid",
    "280": "propionic acid", "281": "sodium propionate", "282": "calcium propionate",
    "290": "carbon dioxide", "296": "malic acid", "297": "fumaric acid", "300": "ascorbic acid (vitamin C)",
    "304": "ascorbyl palmitate", "306": "tocopherols (vitamin E)", "307": "alpha-tocopherol (vitamin E)",
    "319": "TBHQ", "320": "BHA", "321": "BHT", "322": "lecithin", "325": "sodium lactate",
    "327": "calcium lactate", "330": "citric acid", "331": "sodium citrate", "332": "potassium citrate",
    "334": "tartaric acid", "338": "phosphoric acid", "339": "sodium phosphate", "340": "potassium phosphate",
    "341": "calcium phosphate", "343": "magnesium phosphate", "385": "calcium disodium EDTA",
    "392": "rosemary extract", "401": "sodium alginate", "406": "agar", "407": "carrageenan",
    "410": "locust bean gum", "412": "guar gum", "414": "gum arabic", "415": "xanthan gum",
    "417": "tara gum", "418": "gellan gum", "420": "sorbitol", "421": "mannitol", "422": "glycerol",
    "428": "gelatine", "433": "polysorbate 80", "435": "polysorbate 60", "440": "pectin",
    "442": "ammonium phosphatides", "445": "wood rosin esters", "450": "diphosphates", "451": "triphosphates",
    "452": "polyphosphates", "460": "cellulose", "461": "methyl cellulose",
    "464": "hydroxypropyl methyl cellulose", "466": "carboxymethyl cellulose", "470": "fatty acid salts",
    "471": "mono- and diglycerides", "472": "fatty acid esters", "472e": "DATEM", "473": "sucrose esters",
    "475": "polyglycerol esters", "476": "polyglycerol polyricinoleate", "477": "propylene glycol esters",
    "481": "sodium stearoyl lactylate", "491": "sorbitan monostearate", "492": "sorbitan tristearate",
    "500": "sodium bicarbonate or carbonate", "501": "potassium carbonate", "503": "ammonium bicarbonate",
    "508": "potassium chloride", "509": "calcium chloride", "510": "ammonium chloride",
    "516": "calcium sulphate", "524": "sodium hydroxide", "536": "potassium ferrocyanide",
    "541": "sodium aluminium phosphate", "551": "silicon dioxide", "553": "magnesium silicate",
    "570": "fatty acids", "575": "glucono-delta-lactone", "620": "glutamic acid",
    "621": "monosodium glutamate (MSG)", "627": "disodium guanylate", "631": "disodium inosinate",
    "635": "disodium ribonucleotides", "900": "dimethylpolysiloxane", "901": "beeswax",
    "903": "carnauba wax", "904": "shellac", "950": "acesulfame K", "951": "aspartame",
    "952": "cyclamate", "954": "saccharin", "955": "sucralose", "960": "steviol glycosides (stevia)",
    "961": "neotame", "962": "aspartame-acesulfame salt", "965": "maltitol", "967": "xylitol",
    "968": "erythritol", "969": "advantame", "1100": "amylase", "1101": "protease", "1102": "glucose oxidase",
    "1104": "lipase", "1200": "polydextrose", "1400": "dextrin", "1412": "distarch phosphate",
    "1414": "acetylated distarch phosphate", "1420": "acetylated starch",
    "1422": "acetylated distarch adipate", "1440": "hydroxypropyl starch",
    "1442": "hydroxypropyl distarch phosphate", "1450": "starch sodium octenyl succinate",
    "1520": "propylene glycol",
}  # fmt: skip

SULPHITES = {"220", "221", "222", "223", "224", "225", "226", "227", "228"}
CHILD_WARNING_COLOURS = {"102", "104", "110", "122", "124", "129"}  # gov.uk, food additives guidance
SWEETENERS = {"950", "951", "952", "954", "955", "960", "961", "962", "969"}  # the WHO's non-sugar sweeteners
PHENYLALANINE = {"951", "962"}
PHOSPHATES = {"338", "339", "340", "341", "343", "450", "451", "452", "541", "1412", "1414", "1442"}
EGG = {"1105"}  # lysozyme, made from egg white
