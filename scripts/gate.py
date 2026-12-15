"""Members-only lock for the TWP Terminal.

The real terminal page is encrypted (AES-256-GCM, key from the password via
PBKDF2-SHA256) and only the encrypted copy is published as terminal.html.
Members unlock it in the browser with the password shared inside Skool.
The readable page never sits in this public repo.

  Lock:    python scripts/gate.py lock   SOURCE.html terminal.html  (asks for the password)
  Unlock:  python scripts/gate.py unlock terminal.html SOURCE.html  (recovers the source)

Change the password by unlocking with the old one and locking with the new one.
Requires: pip install cryptography
"""
import base64, getpass, json, os, re, sys
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ITER = 250_000
b64 = lambda b: base64.b64encode(b).decode()


def key(pw, salt, it=ITER):
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=it).derive(pw.encode())


TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>TWP Terminal</title><meta name="robots" content="noindex">
<link rel="manifest" href="manifest.webmanifest"><meta name="theme-color" content="#04060E"><link rel="apple-touch-icon" href="icons/apple-touch-icon.png"><link rel="icon" type="image/png" href="icons/favicon-64.png"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,800&family=Plus+Jakarta+Sans:wght@500;700;800&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box}html,body{margin:0;background:#04060E;color:#F6F8FF;font:16px/1.5 "Plus Jakarta Sans",system-ui,sans-serif}
body{min-height:100vh;display:grid;place-items:center;padding:24px;background:radial-gradient(60vmax 60vmax at 10% 0%,#1D4ED855,transparent 60%),radial-gradient(50vmax 50vmax at 100% 20%,#7C3AED55,transparent 60%),#04060E}
main{width:min(100%,420px);padding:30px 26px;border-radius:24px;background:rgba(18,24,52,.7);border:1px solid rgba(190,205,255,.22);backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);box-shadow:0 30px 70px -30px #000}
h1{font:800 40px/1 "Bricolage Grotesque",system-ui,sans-serif;letter-spacing:-.03em;margin:0 0 8px}h1 span{background:linear-gradient(120deg,#3B82F6,#8B5CF6 55%,#E26BFF);-webkit-background-clip:text;background-clip:text;color:transparent}
p{color:#C3CBEA;margin:0 0 20px;font-size:15px}label{display:block;font-size:13px;font-weight:700;color:#C3CBEA;margin-bottom:6px}
input[type=password]{width:100%;font:inherit;font-size:16px;color:inherit;padding:13px 14px;border-radius:14px;border:1px solid rgba(190,205,255,.25);background:rgba(4,6,14,.6)}
input:focus,button:focus-visible{outline:2px solid #38BDF8;outline-offset:2px}
.rem{display:flex;gap:8px;align-items:center;margin:14px 0 18px;font-size:14px;color:#C3CBEA;font-weight:600}.rem input{width:18px;height:18px}
button{width:100%;min-height:48px;border:0;border-radius:14px;font:inherit;font-weight:800;color:#fff;background:linear-gradient(120deg,#3B82F6,#8B5CF6 55%,#E26BFF);cursor:pointer}
.err{color:#FF5C7A;font-size:14px;font-weight:700;min-height:22px;margin-top:12px}a{color:#B9BDFF}.small{font-size:13px;margin:18px 0 0}
</style></head><body><main>
<h1>TWP <span>Terminal</span></h1>
<p>Members-only. Enter the password from The Trading Wealth Project on Skool.</p>
<form id="f"><label for="pw">Password</label><input id="pw" type="password" autocomplete="current-password" required autofocus>
<label class="rem"><input id="rem" type="checkbox" checked>Remember me on this device</label>
<button id="go" type="submit">Unlock terminal</button><div class="err" id="err" role="alert"></div></form>
<p class="small">Not a member yet? <a href="https://www.skool.com/tradingwealthproject">Join The Trading Wealth Project</a></p>
</main>
<script>
{
const P = __PAYLOAD__;
const ub = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const K = "twp-terminal-key";
async function open(raw) {
  const k = await crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["decrypt"]);
  const html = new TextDecoder().decode(await crypto.subtle.decrypt({name: "AES-GCM", iv: ub(P.iv)}, k, ub(P.ct)));
  document.open(); document.write(html); document.close();
}
async function derive(pw) {
  const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(pw), "PBKDF2", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits({name: "PBKDF2", hash: "SHA-256", salt: ub(P.salt), iterations: P.it}, base, 256));
}
(async () => { try { const s = JSON.parse(localStorage.getItem(K) || "null"); if (s && s.salt === P.salt) { await open(ub(s.key)); return; } } catch (e) {} document.getElementById("pw").focus(); })();
document.getElementById("f").addEventListener("submit", async (e) => {
  e.preventDefault(); const err = document.getElementById("err"), go = document.getElementById("go"); err.textContent = ""; go.disabled = true; go.textContent = "Unlocking…";
  try { const raw = await derive(document.getElementById("pw").value.trim()); await crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["decrypt"]).then((k) => crypto.subtle.decrypt({name: "AES-GCM", iv: ub(P.iv)}, k, ub(P.ct)));
    if (document.getElementById("rem").checked) { try { localStorage.setItem(K, JSON.stringify({salt: P.salt, key: btoa(String.fromCharCode(...raw))})); } catch (e2) {} }
    await open(raw);
  } catch (x) { err.textContent = "That password didn't work. Check the latest one in Skool."; go.disabled = false; go.textContent = "Unlock terminal"; }
});
}
</script></body></html>
"""


def lock(src, out, pw):
    salt, iv = os.urandom(16), os.urandom(12)
    ct = AESGCM(key(pw, salt)).encrypt(iv, open(src, "rb").read(), None)
    payload = json.dumps({"salt": b64(salt), "iv": b64(iv), "it": ITER, "ct": b64(ct)})
    open(out, "w").write(TEMPLATE.replace("__PAYLOAD__", payload))
    print("locked", src, "->", out)


def unlock(gated, out, pw):
    m = re.search(r"const P = (\{.*?\});", open(gated).read())
    p = json.loads(m.group(1))
    d = lambda s: base64.b64decode(s)
    html = AESGCM(key(pw, d(p["salt"]), p["it"])).decrypt(d(p["iv"]), d(p["ct"]), None)
    open(out, "wb").write(html)
    print("unlocked", gated, "->", out)


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("lock", "unlock"):
        sys.exit(__doc__)
    pw = os.environ.get("TWP_PASSWORD") or getpass.getpass("Terminal password: ")
    (lock if sys.argv[1] == "lock" else unlock)(sys.argv[2], sys.argv[3], pw)
