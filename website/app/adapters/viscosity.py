"""Reserved adapter; viscosity is supplied by the user for both current modes."""
class ViscosityPredictor:
    def status(self):
        return {"model": "Viscosity", "status": "NOT_IMPLEMENTED", "loaded": False, "version": None}
