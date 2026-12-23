"""Optional browser regression check against an already-running local portal.

Install Playwright and Chromium (see README). This does not change data or load models.
"""

import argparse
import os
import re

from playwright.sync_api import expect, sync_playwright


def check(url):
    username = os.environ.get("ATLAS_PREVIEW_USER")
    password = os.environ.get("ATLAS_PREVIEW_PASSWORD")
    credentials = {"username": username, "password": password} if username and password else None
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        try:
            for width in (360, 768, 1440):
                page = browser.new_page(viewport={"width": width, "height": 860}, http_credentials=credentials)
                problems = []
                api_failures = []

                def failed_request(request):
                    dataset_refresh = any(f"/api/dataset/{path}?" in request.url for path in ("figures", "records"))
                    if "/api/" in request.url and not (dataset_refresh and request.failure == "net::ERR_ABORTED"):
                        problems.append((request.url, request.failure))

                page.on("pageerror", lambda error, sink=problems: sink.append(str(error)))
                page.on("console", lambda msg: problems.append(msg.text) if msg.type == "error" else None)
                page.on("requestfailed", failed_request)
                page.on("response", lambda res: api_failures.append(res.status) if "/api/" in res.url and res.status >= 400 else None)
                for route, ready in [
                    ("/", "#home-chart svg"),
                    ("/explore", "#explore-chart svg"),
                    ("/predict", "#model-panels .out-row"),
                    ("/models", "[data-status].status"),
                ]:
                    page.goto(url.rstrip("/") + route)
                    expect(page.locator(ready).first).to_be_visible()
                    expect(page.locator("nav [aria-current=page]")).to_have_attribute(
                        "href", route
                    )
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= window.innerWidth"
                    ), (width, route, "page overflow")
                    if route == "/explore":
                        page.select_option("[name=cation]", "Li")
                        page.select_option("[name=anion]", "PF6")
                        page.select_option("[name=solvent]", "EC")
                        expect(page.locator("#count")).to_have_text("8 records")
                        for tab in ("trend", "solvents", "distribution"):
                            page.locator(f"[data-plot={tab}]").click()
                            expect(page.locator("#plot-caption")).to_contain_text(
                                "8 reported values"
                            )
                            expect(
                                page.locator("#explore-chart details")
                            ).to_be_visible()
                    if route == "/predict":
                        loaded = page.locator("#model-panels .status").first.inner_text() == "LOADED"
                        expect(page.locator("#model-panels .status")).to_have_text(
                            ["LOADED" if loaded else "NOT LOADED", re.compile(r"^(LOADED|NOT LOADED|INFERENCE_UNAVAILABLE)$")]
                        )
                        page.locator("#example").click()
                        expect(page.locator("#form-result")).to_contain_text(
                            "Inputs copied"
                        )
                        molality = page.locator("[name=concentration_mol_kg]")
                        expect(molality).to_have_attribute("type", "number")
                        molality.fill("0")
                        assert not molality.evaluate("el => el.checkValidity()")
                        molality.fill("5")
                        expect(page.locator("#molality-warning")).to_contain_text("outside")
                        molality.fill("1.23")
                        expect(page.locator("#molality-warning")).to_contain_text("Between sampled")
                        if loaded:
                            for mode, value in (("composition", "1.23"), ("automatic", "2.65")):
                                page.select_option("[name=coordination_mode]", mode)
                                molality.fill(value)
                                if mode == "automatic":
                                    page.fill("[name=viscosity_mpa_s]", "1.2")
                                with page.expect_response(lambda res: res.url.endswith("/api/predict")) as info:
                                    page.locator("button[type=submit]").click()
                                response = info.value
                                assert response.ok
                                assert response.request.post_data_json["concentration_mol_kg"] == float(value)
                                expect(page.locator("#form-result")).to_contain_text("Conductivity estimated")
                            for kind in ("coordination", "viscosity"):
                                page.locator("#estimate-" + kind).click()
                                expect(page.locator("#form-result")).to_contain_text("Independent " + kind)
                        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not problems, problems
                assert not api_failures, api_failures
                page.close()
                print(
                    f"{width}px: all four pages and interactive checks passed",
                    flush=True,
                )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:8000")
    check(parser.parse_args().url)
