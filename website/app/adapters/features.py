"""Feature ordering shared by the pinned Phase 3 and Coordination V1 releases."""
import math


def composition_features(mapping, cation, anion, solvent, molality):
    import numpy as np

    if cation not in mapping["cations"] or anion not in mapping["anions"] or solvent not in mapping["solvents"]:
        raise ValueError("Unknown OEDB chemical identity")
    if isinstance(molality, bool) or not math.isfinite(molality) or molality <= 0:
        raise ValueError("Molality must be finite and greater than zero")
    m = float(molality)
    sd = mapping["entries"]["solvent"][solvent]["descriptors"]
    ad = mapping["entries"]["anion"][anion]["descriptors"]
    row = sd + ad + [float(cation == c) for c in mapping["cations"]]
    row += [float(anion == a) for a in mapping["anions"]]
    row += [m, math.log10(m), m * m, m / (m + 1000 / sd[0])]
    if len(row) != len(mapping["features"]) or not all(map(math.isfinite, row)):
        raise ValueError("Invalid composition feature vector")
    return np.asarray([row])


def physical_features(molality, viscosity, coordination):
    if viscosity is None or not math.isfinite(viscosity) or viscosity <= 0:
        raise ValueError("Positive viscosity required")
    if coordination is None or len(coordination) != 2 or not all(
        value is not None and math.isfinite(value) and value > 0 for value in coordination
    ):
        raise ValueError("Both coordination numbers must be positive")
    a, b = coordination
    log_m, log_v = math.log10(molality), math.log10(viscosity)
    row = [log_v, a, b, math.log10(a), math.log10(b), a / (a + b), log_m - log_v]
    return row, log_m - 0.5 * log_v
