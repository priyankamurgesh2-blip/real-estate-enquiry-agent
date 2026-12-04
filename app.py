

def answer_property_question(question):
    q = normalise_question(question)

    requested_type = detect_property_type(q)
    requested_location, unknown_location = detect_location(q)
    max_price = detect_max_budget(q)

    if unknown_location:
        return (
            "Our demo currently covers Vijayawada and Guntur. "
            f"We don't have sample listings in {unknown_location} yet."
        )

    if re.search(r"\bbhk\b", q) and requested_type is None:
        return "Did you mean 1BHK, 2BHK, or 3BHK?"

    has_filter = (
        requested_type is not None
        or requested_location is not None
        or max_price is not None
    )

    if not has_filter:
        return (
            "Please mention your property type, location, or budget. "
            "Example: 2BHK in Vijayawada under 40 lakhs."
        )

    matches = []

    for p in PROPERTIES:
        if requested_type and p["type"] != requested_type:
            continue
        if requested_location and p["location"] != requested_location:
            continue
        if max_price is not None and p["price"] > max_price:
            continue

        score = 0
        reasons = []

        if requested_type and p["type"] == requested_type:
            score += 40
            reasons.append("Property type matches")

        if requested_location and p["location"] == requested_location:
            score += 30
            reasons.append("Location matches")

        if max_price is not None and p["price"] <= max_price:
            score += 30
            reasons.append("Within your budget")

        matches.append({
            "property": p,
            "score": score,
            "reasons": reasons,
        })

    matches.sort(
        key=lambda item: (
            item["score"],
            -item["property"]["price"]
        ),
        reverse=True,
    )

    if not matches:
        return (
            "I couldn't find a property matching all your requirements. "
            "Try changing your budget, property type, or location. "
            "Our sample listings cover Vijayawada and Guntur."
        )

    lines = []

    for index, item in enumerate(matches, start=1):
        p = item["property"]
        reasons = ", ".join(item["reasons"])

        label = "BEST MATCH" if index == 1 else "ALSO MATCHES"

        lines.append(
            f"{index}. {p['name']} — {label}\n"
            f"   {p['type']} | {p['location']} | "
            f"₹{p['price']} lakhs\n"
            f"   Why it matches: {reasons}"
        )

    return (
        "Here are your ranked property matches:\n\n"
        + "\n\n".join(lines)
        + "\n\nThese are fictional demo listings, not verified properties."
    )
