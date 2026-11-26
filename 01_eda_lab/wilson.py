import numpy as np 

def _wilson(k, n, z=1.96):
    """Proportie met 95%-betrouwbaarheidsinterval (Wilson), ook goed bij kleine aantallen."""
    if n == 0:
        return np.nan, np.nan, np.nan
    p = k / n
    d = 1 + z**2 / n
    midden = (p + z**2 / (2 * n)) / d
    marge = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / d
    return p, midden - marge, midden + marge