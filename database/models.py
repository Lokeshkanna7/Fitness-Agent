"""Map the canonical SQL schema; avoid maintaining duplicate DDL."""
from sqlalchemy.ext.automap import automap_base

def load_models(engine):
    base = automap_base()
    base.prepare(autoload_with=engine)
    return base.classes
