#!/usr/bin/env python3
"""
My Xbox Library - 主調度與命令列入口

  python xlib.py --probe                  # 逐段連線健檢 (登入 → 三個來源)，只存原始回應，不寫 DB
  python xlib.py --all                    # 同步 + 反查商店 + 產出 report.html
  python xlib.py --all --skip-scrape      # 不重查商店 (用快取 / 既有 products)，只同步 + 報表
  python xlib.py --sync                   # 只同步三個來源 (Collections / Orders / TitleHub)
  python xlib.py --scrape                 # 只反查商店資訊 (--force-scrape 無視快取；--verify-urls 驗證網址)
  python xlib.py --report                 # 只重新產出報表 (--anonymous 去個資)
  python xlib.py --all --market TW        # 覆寫帳號預設市場
  python xlib.py --import-manual f.csv    # 手動匯入 (主機媒體櫃看得到但 API 撈不到的商品)
  python xlib.py --logout                 # 刪除本機 token 快取
"""

import argparse
import logging
import sys

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s - %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger("xlib")


def main():
    from i18n import resolve_ui_lang, set_ui_lang, t
    from config import SUPPORTED_UI_LANGS

    # --ui-lang 要在建立 parser (help 文字) 之前先從 argv 解出來，故先掃一次
    pre_lang = None
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == "--ui-lang" and i + 1 < len(argv):
            pre_lang = argv[i + 1]
        elif a.startswith("--ui-lang="):
            pre_lang = a.split("=", 1)[1]
    set_ui_lang(resolve_ui_lang(pre_lang))

    parser = argparse.ArgumentParser(description=t("cli.description"),
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--all", action="store_true", help=t("cli.help.all"))
    g.add_argument("--sync", action="store_true", help=t("cli.help.sync"))
    g.add_argument("--scrape", action="store_true", help=t("cli.help.scrape"))
    g.add_argument("--report", action="store_true", help=t("cli.help.report"))
    g.add_argument("--probe", action="store_true", help=t("cli.help.probe"))
    g.add_argument("--logout", action="store_true", help=t("cli.help.logout"))
    g.add_argument("--import-manual", metavar="CSV", help=t("cli.help.import_manual"))

    parser.add_argument("--skip-scrape", action="store_true", help=t("cli.help.skip_scrape"))
    parser.add_argument("--skip-report", action="store_true", help=t("cli.help.skip_report"))
    parser.add_argument("--force-scrape", action="store_true", help=t("cli.help.force_scrape"))
    parser.add_argument("--verify-urls", action="store_true", help=t("cli.help.verify_urls"))
    parser.add_argument("--anonymous", action="store_true", help=t("cli.help.anonymous"))
    parser.add_argument("--lang", default=None, help=t("cli.help.lang"))
    parser.add_argument("--market", default=None, help=t("cli.help.market"))
    parser.add_argument("--ui-lang", default=None, choices=SUPPORTED_UI_LANGS, help=t("cli.help.ui_lang"))
    parser.add_argument("--no-interactive", action="store_true", help=t("cli.help.no_interactive"))
    parser.add_argument("--output", default="report.html", help=t("cli.help.output"))
    args = parser.parse_args()

    set_ui_lang(resolve_ui_lang(args.ui_lang))

    from config import DEFAULT_LANG
    lang = args.lang or DEFAULT_LANG

    if args.logout:
        from auth import XboxAuth
        XboxAuth.logout()
        return

    if args.probe:
        from library_sync import LibrarySync
        ok = LibrarySync(market_override=args.market, allow_interactive=not args.no_interactive, lang=lang).probe()
        sys.exit(0 if ok else 1)

    if args.import_manual:
        from library_sync import LibrarySync
        LibrarySync(market_override=args.market, allow_interactive=False, lang=lang).import_manual(args.import_manual, args.market)
        if not args.skip_report:
            _report(lang, args.anonymous, args.output)
        return

    do_sync = args.all or args.sync or not (args.scrape or args.report)
    do_scrape = (args.all or args.scrape or not (args.sync or args.report)) and not args.skip_scrape
    do_report = (not args.skip_report) and (args.all or args.report or not (args.sync or args.scrape))

    if do_sync:
        from library_sync import LibrarySync
        logger.info(t("cli.step_sync"))
        LibrarySync(market_override=args.market, allow_interactive=not args.no_interactive, lang=lang).sync()
    if do_scrape:
        from catalog import CatalogScraper
        logger.info(t("cli.step_scrape"))
        CatalogScraper(lang=lang, force=args.force_scrape).scrape(verify_urls=args.verify_urls)
    if do_report:
        _report(lang, args.anonymous, args.output)

    from database import Database
    logger.info(t("cli.done", stats=Database().get_stats()))


def _report(lang: str, anonymous: bool, output: str):
    from html_generator import ReportGenerator
    from i18n import get_ui_lang, t
    logger.info(t("cli.step_report"))
    ReportGenerator(lang=lang, ui_lang=get_ui_lang()).generate(output, anonymous=anonymous)


if __name__ == "__main__":
    main()
