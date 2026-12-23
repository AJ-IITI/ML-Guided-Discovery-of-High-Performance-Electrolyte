"""Exact SMI-TED formulation tokens and frozen numerical preprocessing."""
import re



def encode(text, bundle):
    import numpy as np
    pieces = []
    for component in text.split("<eos>"):
        terms = re.findall(bundle["pattern"], component)
        if "".join(terms) != component:
            raise ValueError("Unsupported formulation token")
        pieces.extend(terms)
        pieces.append("<eos>")
    ids = [bundle["bos"], *[bundle["tokens"][p] for p in pieces]]
    if len(ids) > bundle["width"] or bundle["pad"] in ids:
        raise ValueError("Token sequence outside the verified catalogue window")
    return np.asarray(ids, dtype=np.int64)


def inputs_for(bundle, features, cation, anion, solvent, molality):
    import numpy as np
    x = features.vector(cation, anion, solvent, molality)
    fraction = x[0, 39]
    salt = bundle["salts"][f"{cation}/{anion}"]
    solvent_smiles = bundle["solvents"][solvent]
    text = "<eos>".join((salt, f"{100*fraction:.6f}", solvent_smiles, f"{100*(1-fraction):.6f}", *["O", "0.0"]*4))
    encoded = encode(text, bundle)
    ids = np.full((1,bundle["width"]),bundle["pad"],dtype=np.int64)
    mask = np.zeros_like(ids)
    ids[0,:len(encoded)] = encoded
    mask[0,:len(encoded)] = 1
    imputed = np.where(np.isnan(x),bundle["median"],x)
    numerical = ((imputed-bundle["mean"])/bundle["scale"]).astype(np.float32)
    return dict(ids=ids,mask=mask,numeric_features=numerical)
