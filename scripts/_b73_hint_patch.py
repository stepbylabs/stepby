import io, sys

PATH = r"D:\Projects\stepby\stepby-vue\tests\e2e\deep-e2e.mjs"

PAIRS = [
    (r"listHint: /\/system\/role\/authUser\/allocatedList\?/",
     r"listHint: /\/system\/role\/authUser\/allocatedList(\?|$)/", 1),
    (r"listHint: /\/system\/dict\/data\/list\?/",
     r"listHint: /\/system\/dict\/data\/list(\?|$)/", 2),
    (r"listHint: /\/system\/notice\/list\?(?!noticeType=F)/",
     r"listHint: /\/system\/notice\/list(\?(?!noticeType=F)|$)/", 2),
    (r"listHint: /\/monitor\/online\/list\?/",
     r"listHint: /\/monitor\/online\/list(\?|$)/", 3),
    (r"listHint: /\/monitor\/my-session\/list\?/",
     r"listHint: /\/monitor\/my-session\/list(\?|$)/", 2),
    (r"listHint: /\/monitor\/logininfor\/list\?/",
     r"listHint: /\/monitor\/logininfor\/list(\?|$)/", 1),
    (r"listHint: /\/monitor\/job\/list\?/",
     r"listHint: /\/monitor\/job\/list(\?|$)/", 1),
    (r"listHint: /\/system\/task\/list\?/",
     r"listHint: /\/system\/task\/list(\?|$)/", 1),
    (r"listHint: /\/system\/notice\/readUsers\/list\?/",
     r"listHint: /\/system\/notice\/readUsers\/list(\?|$)/", 1),
    (r"listHint: /\/monitor\/operlog\/list\?/",
     r"listHint: /\/monitor\/operlog\/list(\?|$)/", 1),
    (r"listHint: /\/monitor\/jobLog\/list\?/",
     r"listHint: /\/monitor\/jobLog\/list(\?|$)/", 1),
    (r"listHint: /\/tool\/gen\/list\?/",
     r"listHint: /\/tool\/gen\/list(\?|$)/", 1),
    (r"api: /\/system\/user\/list\?/", r"api: /\/system\/user\/list(\?|$)/", 1),
    (r"api: /\/system\/role\/list\?/", r"api: /\/system\/role\/list(\?|$)/", 1),
    (r"api: /\/system\/post\/list\?/", r"api: /\/system\/post\/list(\?|$)/", 1),
    (r"api: /\/system\/dict\/type\/list\?/", r"api: /\/system\/dict\/type\/list(\?|$)/", 1),
    (r"api: /\/system\/config\/list\?/", r"api: /\/system\/config\/list(\?|$)/", 1),
    (r"api: /\/monitor\/operlog\/list\?/", r"api: /\/monitor\/operlog\/list(\?|$)/", 1),
]

with io.open(PATH, encoding="utf-8", newline="") as fh:
    text = fh.read()

total = 0
for old, new, expect in PAIRS:
    n = text.count(old)
    if n != expect:
        print("MISMATCH %r found=%d expect=%d" % (old, n, expect))
        sys.exit(1)
    text = text.replace(old, new)
    total += n

leftover = [ln for ln in text.split("\n") if r"\?" in ln and "listHint: /" in ln]
print("replaced:", total)
print("leftover hints with escaped ?:", len(leftover))
for ln in leftover:
    print("  ", ln.strip()[:140])

with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(text)
print("OK")
