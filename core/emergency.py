def contingency(result, breakdown=False):
    if breakdown:
        return "NO SAFE ROUTE AVAILABLE", (
            "Vehicle breakdown reported.", "Mark the vehicle immobilized and secure the load.",
            "Suspend routing for this vehicle.", "Assess reserve for stationary auxiliary loads.",
            "Request simulated vehicle recovery.", "Reassign undelivered orders and update commitments.")
    if result.recommended:
        route = result.recommended
        return "SAFE RECOVERY OPTION", (
            "Synthetic incident assessed.", f"Minimum SoC on recovery plan is {route.driven.minimum:.1%}.",
            f"Select {route.label}.", f"Charge at {route.station}." if route.station else "No charge required.",
            "Use the validated dispatch plan.", "Update the estimated delivery time.")
    battery = any(r.driven.accessible for r in result.routes)
    return "NO SAFE ROUTE AVAILABLE", (
        "Disruption or battery constraint detected.",
        "Check battery reserve and confirm that the vehicle can remain stationary safely.",
        "Hold or cancel dispatch.",
        "No complete plan via an assumed available compatible charger was found.",
        "Request simulated mobile charging." if battery else "Request simulated vehicle recovery if stranded.",
        "Reassign undelivered orders and update delivery commitments.")
