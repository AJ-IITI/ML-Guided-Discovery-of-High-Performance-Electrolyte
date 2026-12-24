"""Check the dual-model Atlas release locally or on an authenticated preview."""
import argparse
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def run(origin, screenshot_dir=None):
    credentials = {
        "username": os.environ["ATLAS_PREVIEW_USER"],
        "password": os.environ["ATLAS_PREVIEW_PASSWORD"],
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        expect.set_options(timeout=30000)
        for width in (390, 768, 1440):
            ctx = browser.new_context(viewport={"width":width,"height":940},http_credentials=credentials)
            page = ctx.new_page()
            page.set_default_timeout(45000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
            page.on("response", lambda response: errors.append(
                f"{response.status} {response.url}") if "/api/" in response.url and response.status >= 400 else None)
            page.add_init_script("""
                const originalFetch = window.fetch.bind(window);
                const modelStatusGate = new Promise(resolve => { window.releaseModelStatus = resolve; });
                window.fetch = async (resource, options) => {
                    if (location.pathname === "/predict" && String(resource).endsWith("/api/models/status")) {
                        window.modelStatusRequested = true;
                        await modelStatusGate;
                    }
                    return originalFetch(resource, options);
                };
            """)
            assert page.goto(origin+"/predict",timeout=60000).ok
            page.wait_for_function("window.modelStatusRequested === true")
            submit = page.locator('button[type="submit"]')
            models = page.locator('[name="model_choice"]')
            expect(submit).to_be_disabled()
            expect(models).to_be_disabled()
            page.evaluate("window.releaseModelStatus()")
            for name,value in (("cation","Li"),("anion","PF6"),("solvent","EC")):
                page.locator(f'[name="{name}"]').select_option(value)
            expect(models).to_have_value("hgb_svr")
            expect(submit).to_be_enabled()
            models.select_option("both")
            m = page.locator('[name="concentration_mol_kg"]')
            for concentration in (1.0,1.25):
                m.fill(str(concentration))
                with page.expect_response(lambda r: r.url.endswith("/api/predict"),timeout=60000) as found:
                    submit.click()
                res=found.value
                assert res.ok
                values=res.json()
                assert set(values["predictions"])=={"hgb_svr","smited"}
                assert all(v["conductivity_mS_cm"] is not None for v in values["predictions"].values())
                assert values["formulation"]["concentration_mol_kg"]==concentration
                expect(page.locator("#oedb-reference")).to_contain_text(
                    "MD record" if concentration==1 else "No exact OEDB reference")
                if concentration==1.25:
                    expect(page.locator("#molality-warning")).to_contain_text("Between sampled OEDB")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if screenshot_dir and (width,concentration) in ((390,1.25),(1440,1.0)):
                    name="Atlas_Predict_Mobile.png" if width==390 else "Atlas_Predict_Desktop.png"
                    page.screenshot(path=screenshot_dir/name,full_page=True)
            assert page.goto(origin+"/models",timeout=60000).ok
            expect(page.locator("#benchmark-rows tr")).to_have_count(6)
            for chart in ("parity","mae","solvents","curve"):
                canvas=page.locator("#research-"+chart)
                expect(canvas).to_be_visible()
                assert canvas.evaluate("c => c.width > 0 && c.height > 0")
            page.locator("#parity-scale").select_option("log")
            expect(page.locator("#parity-caption")).to_contain_text("held-out formulations")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if screenshot_dir and width==1440:
                page.screenshot(path=screenshot_dir/"Atlas_Research_Desktop.png",full_page=True)
            assert not errors,errors
            print(f"{width}px: both live models, exact references, decimal inputs and research plots passed",flush=True)
            ctx.close()
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--screenshots",type=Path)
    args=parser.parse_args()
    run(args.origin.rstrip("/"),args.screenshots)
