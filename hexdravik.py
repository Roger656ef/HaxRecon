#!/usr/bin/env python3
"""
HexDravik - Find Usernames Across Social Networks
Version: 4.2.0

Interface: Sherlock-style + Hacker aesthetic
"""

from __future__ import annotations

import csv
import json
import os
import re
import signal
import sys
import time
from argparse import ArgumentParser, RawDescriptionHelpFormatter
from concurrent.futures import ThreadPoolExecutor, as_completed
from enum import Enum
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

APP_NAME = "HexDravik"
VERSION = "4.2.0"

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:129.0) "
    "Gecko/20100101 Firefox/129.0"
)


# ---------------------------------------------------------------------------
# Hacker-style ANSI colors
# ---------------------------------------------------------------------------
class Fore:
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    CYAN = "\033[96m"
    MAGENTA = "\033[95m"
    WHITE = "\033[97m"
    GRAY = "\033[90m"
    RESET = "\033[39m"


class Style:
    BRIGHT = "\033[1m"
    DIM = "\033[2m"
    RESET_ALL = "\033[0m"


# ---------------------------------------------------------------------------
# Query status
# ---------------------------------------------------------------------------
class QueryStatus(Enum):
    CLAIMED = "Claimed"
    AVAILABLE = "Available"
    UNKNOWN = "Unknown"
    ILLEGAL = "Illegal"
    WAF = "WAF"

    def __str__(self):
        return self.value


class QueryResult:
    def __init__(self, username, site_name, site_url_user, status,
                 query_time=None, context=None):
        self.username = username
        self.site_name = site_name
        self.site_url_user = site_url_user
        self.status = status
        self.query_time = query_time
        self.context = context

    def __str__(self):
        status = str(self.status)
        if self.context is not None:
            status += f" ({self.context})"
        return status


# ---------------------------------------------------------------------------
# Hacker-style interface
# ---------------------------------------------------------------------------
globvar = 0


class QueryNotifyPrint:
    def __init__(self, result=None, verbose=False, print_all=False):
        self.result = result
        self.verbose = verbose
        self.print_all = print_all

    def start(self, message):
        print()
        print(Style.BRIGHT + Fore.GREEN + "  [" +
              Fore.YELLOW + "*" +
              Fore.GREEN + "] " +
              Fore.WHITE + f"target: " +
              Fore.CYAN + f"{message}")
        print(Style.BRIGHT + Fore.GREEN + "  [" +
              Fore.YELLOW + "*" +
              Fore.GREEN + "] " +
              Fore.WHITE + "scanning social networks...")
        print()

    def countResults(self):
        global globvar
        globvar += 1
        return globvar

    def update(self, result):
        self.result = result
        rt = ""
        if self.result.query_time is not None and self.verbose:
            rt = f" {Style.DIM}[{round(self.result.query_time * 1000)}ms]{Style.RESET_ALL}"

        if result.status == QueryStatus.CLAIMED:
            self.countResults()
            print(Style.BRIGHT + Fore.GREEN + "  [+]" +
                  Fore.WHITE + f" {self.result.site_name}" +
                  Fore.GRAY + ":" +
                  Style.RESET_ALL + f" {Fore.CYAN}{self.result.site_url_user}" +
                  rt)

        elif result.status == QueryStatus.AVAILABLE:
            if self.print_all:
                print(Style.BRIGHT + Fore.GRAY + "  [-]" +
                      Fore.GRAY + f" {self.result.site_name}:" +
                      Fore.YELLOW + " Not Found" +
                      Style.RESET_ALL + rt)

        elif result.status == QueryStatus.UNKNOWN:
            if self.print_all:
                print(Style.BRIGHT + Fore.YELLOW + "  [!]" +
                      Fore.GRAY + f" {self.result.site_name}:" +
                      Fore.RED + f" {self.result.context}" +
                      Style.RESET_ALL + rt)

        elif result.status == QueryStatus.ILLEGAL:
            if self.print_all:
                print(Style.BRIGHT + Fore.YELLOW + "  [!]" +
                      Fore.GRAY + f" {self.result.site_name}:" +
                      Fore.YELLOW + " illegal username format" +
                      Style.RESET_ALL + rt)

        elif result.status == QueryStatus.WAF:
            if self.print_all:
                print(Style.BRIGHT + Fore.RED + "  [x]" +
                      Fore.GRAY + f" {self.result.site_name}:" +
                      Fore.RED + " blocked by WAF (proxy may help)" +
                      Style.RESET_ALL + rt)

        else:
            raise ValueError(
                f"Unknown Query Status '{result.status}' for site '{self.result.site_name}'"
            )

    def finish(self, message="The processing has been finished."):
        NumberOfResults = self.countResults() - 1
        print()
        print(Style.BRIGHT + Fore.GREEN + "  [" +
              Fore.YELLOW + "*" +
              Fore.GREEN + "] " +
              Fore.WHITE + "scan complete — " +
              Fore.GREEN + f"{NumberOfResults} " +
              Fore.WHITE + "profiles found" +
              Style.RESET_ALL)
        print()


# ---------------------------------------------------------------------------
# Site data
# ---------------------------------------------------------------------------
class SiteInformation:
    def __init__(self, name, url_home, url_username_format, username_claimed,
                 information, is_nsfw):
        self.name = name
        self.url_home = url_home
        self.url_username_format = url_username_format
        self.username_claimed = username_claimed
        self.information = information
        self.is_nsfw = is_nsfw


class SitesInformation:
    def __init__(self, data_file_path):
        if not data_file_path:
            data_file_path = "data.json"
        if data_file_path.lower().startswith("http"):
            import urllib.request
            response = urllib.request.urlopen(data_file_path, timeout=30)
            site_data = json.loads(response.read().decode("utf-8"))
        else:
            with open(data_file_path, "r", encoding="utf-8") as file:
                site_data = json.load(file)

        site_data.pop("$schema", None)
        self.sites = {}
        for site_name in site_data:
            try:
                self.sites[site_name] = SiteInformation(
                    site_name,
                    site_data[site_name]["urlMain"],
                    site_data[site_name]["url"],
                    site_data[site_name]["username_claimed"],
                    site_data[site_name],
                    site_data[site_name].get("isNSFW", False),
                )
            except KeyError as error:
                raise ValueError(
                    f"Problem parsing json contents at '{data_file_path}':  Missing attribute {error}."
                )

    def remove_nsfw_sites(self, do_not_remove=[]):
        do_not_remove = [site.casefold() for site in do_not_remove]
        self.sites = {
            site: info for site, info in self.sites.items()
            if not (info.is_nsfw and site.casefold() not in do_not_remove)
        }

    def __iter__(self):
        for site_name in self.sites:
            yield self.sites[site_name]

    def __len__(self):
        return len(self.sites)


# ---------------------------------------------------------------------------
# Fetch logic
# ---------------------------------------------------------------------------
class LimitedRedirectHandler(HTTPRedirectHandler):
    max_redirections = 5

    def __init__(self, max_redirects=5):
        super().__init__()
        self.max_redirections = max_redirects


def interpolate_string(input_object, username):
    if isinstance(input_object, str):
        return input_object.replace("{}", username)
    elif isinstance(input_object, dict):
        return {k: interpolate_string(v, username) for k, v in input_object.items()}
    elif isinstance(input_object, list):
        return [interpolate_string(i, username) for i in input_object]
    return input_object


def check_for_parameter(username):
    return "{?}" in username


checksymbols = ["_", "-", "."]


def multiple_usernames(username):
    return [username.replace("{?}", i) for i in checksymbols]


WAFHitMsgs = [
    r'.loading-spinner{visibility:hidden}body.no-js .challenge-running',
    r'<span id="challenge-error-text">',
    r'AwsWafIntegration.forceRefreshToken',
    r'{return l.onPageView}}),Object.defineProperty(r,"perimeterxIdentifiers"',
]


def get_response(url, headers, timeout, method="GET", payload=None, allow_redirects=True):
    handlers = [LimitedRedirectHandler(5)]
    opener = build_opener(*handlers)
    req_headers = {"User-Agent": USER_AGENT, **headers}
    data = None
    if payload:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = Request(url, headers=req_headers, data=data, method=method)
    start = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(500_000).decode("utf-8", errors="replace")
            return resp.getcode(), body, resp.geturl(), time.monotonic() - start, None
    except HTTPError as e:
        try:
            body = e.read(200_000).decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return e.code, body, url, time.monotonic() - start, None
    except URLError as e:
        return None, "", url, time.monotonic() - start, str(e.reason)
    except Exception as e:
        return None, "", url, time.monotonic() - start, str(e)


# ---------------------------------------------------------------------------
# Core Sherlock logic
# ---------------------------------------------------------------------------
def sherlock(username, site_data, query_notify, proxy=None, timeout=60):
    query_notify.start(username)
    results_total = {}

    def process_site(item):
        social_network, net_info = item
        results_site = {"url_main": net_info.get("urlMain")}
        headers = {"User-Agent": USER_AGENT}
        if "headers" in net_info:
            headers.update(net_info["headers"])

        url = interpolate_string(net_info["url"], username.replace(' ', '%20'))
        regex_check = net_info.get("regexCheck")
        if regex_check and re.search(regex_check, username) is None:
            results_site["status"] = QueryResult(
                username, social_network, url, QueryStatus.ILLEGAL
            )
            results_site["url_user"] = ""
            results_site["http_status"] = ""
            results_site["response_text"] = ""
            return social_network, results_site

        results_site["url_user"] = url
        url_probe = net_info.get("urlProbe")
        request_method = net_info.get("request_method", "GET")
        request_payload = net_info.get("request_payload")

        if request_payload is not None:
            request_payload = interpolate_string(request_payload, username)

        if url_probe is None:
            url_probe = url
        else:
            url_probe = interpolate_string(url_probe, username)

        allow_redirects = net_info.get("errorType") != "response_url"
        http_status, body, final_url, elapsed, error_text = get_response(
            url_probe, headers, timeout, method=request_method,
            payload=request_payload, allow_redirects=allow_redirects,
        )

        error_type = net_info["errorType"]
        if isinstance(error_type, str):
            error_type = [error_type]

        query_status = QueryStatus.UNKNOWN
        error_context = error_text

        if error_text is not None:
            error_context = error_text
        elif any(hitMsg in body for hitMsg in WAFHitMsgs):
            query_status = QueryStatus.WAF
        else:
            if any(errtype not in ["message", "status_code", "response_url"] for errtype in error_type):
                error_context = f"Unknown error type '{error_type}' for {social_network}"
                query_status = QueryStatus.UNKNOWN
            else:
                if "message" in error_type:
                    error_flag = True
                    errors = net_info.get("errorMsg")
                    if isinstance(errors, str):
                        if errors in body:
                            error_flag = False
                    else:
                        for error in (errors or []):
                            if error in body:
                                error_flag = False
                                break
                    query_status = QueryStatus.CLAIMED if error_flag else QueryStatus.AVAILABLE

                if "status_code" in error_type and query_status is not QueryStatus.AVAILABLE:
                    error_codes = net_info.get("errorCode")
                    query_status = QueryStatus.CLAIMED
                    if isinstance(error_codes, int):
                        error_codes = [error_codes]
                    if error_codes is not None and http_status in error_codes:
                        query_status = QueryStatus.AVAILABLE
                    elif http_status is None or http_status >= 300 or http_status < 200:
                        query_status = QueryStatus.AVAILABLE

                if "response_url" in error_type and query_status is not QueryStatus.AVAILABLE:
                    if http_status is not None and 200 <= http_status < 300:
                        query_status = QueryStatus.CLAIMED
                    else:
                        query_status = QueryStatus.AVAILABLE

        # --- SPECIAL CASES: login wall = exists ---
        body_lower = body.lower()
        sn = social_network.lower()

        if sn == "instagram":
            if "sorry, this page isn't available" in body_lower:
                query_status = QueryStatus.AVAILABLE
            elif any(h in body_lower for h in (
                "log in to instagram", "login", "sign up to see photos",
                "join instagram", "see photos and videos from",
            )):
                query_status = QueryStatus.CLAIMED

        if sn == "facebook":
            if "this content isn't available" in body_lower:
                query_status = QueryStatus.AVAILABLE
            elif any(h in body_lower for h in (
                "log in to facebook", "login to facebook", "create new account",
            )):
                query_status = QueryStatus.CLAIMED

        if sn == "snapchat":
            if "page not found" in body_lower or "couldn't find" in body_lower:
                query_status = QueryStatus.AVAILABLE
            elif "log in" in body_lower or "sign up" in body_lower:
                query_status = QueryStatus.CLAIMED

        if sn == "linkedin":
            if "profile not found" in body_lower or "page doesn't exist" in body_lower:
                query_status = QueryStatus.AVAILABLE
            elif "sign in" in body_lower or "authwall" in body_lower or "log in" in body_lower:
                query_status = QueryStatus.CLAIMED

        if sn == "youtube":
            if "this page isn't available" in body_lower or "404 not found" in body_lower:
                query_status = QueryStatus.AVAILABLE
            elif "consent" in body_lower or "before you continue" in body_lower:
                query_status = QueryStatus.CLAIMED

        result = QueryResult(
            username=username,
            site_name=social_network,
            site_url_user=url,
            status=query_status,
            query_time=elapsed,
            context=error_context,
        )
        results_site["status"] = result
        results_site["http_status"] = http_status
        results_site["response_text"] = body
        return social_network, results_site

    with ThreadPoolExecutor(max_workers=20) as ex:
        futures = [ex.submit(process_site, item) for item in site_data.items()]
        for fut in as_completed(futures):
            try:
                social_network, results_site = fut.result()
            except Exception:
                continue
            results_total[social_network] = results_site
            query_notify.update(results_site["status"])

    return results_total


# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------
def print_banner():
    banner = r"""
    __  __               ____                    _ __
   / / / /__  _  ______ / __ \_________ __   __(_) |/ /
  / /_/ / _ \| |/_/ __ `/ / / / ___/ __ `/ | / / /|  /
 / __  /  __/>  </ /_/ / /_/ / /  / /_/ /| |/ / / /|_|
/_/ /_/\___/_/|_|\__,_/_____/_/   \__,_/ |___/_/_/ (_)
"""
    print(Style.BRIGHT + Fore.GREEN + banner + Style.RESET_ALL)
    print(Fore.GREEN + "  root@hexdravik" + Fore.WHITE + ":~# " +
          Fore.CYAN + f"{APP_NAME} v{VERSION}" + Style.RESET_ALL)
    print(Fore.GRAY + "  -- username footprint checker --" + Style.RESET_ALL)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = ArgumentParser(
        formatter_class=RawDescriptionHelpFormatter,
        description=f"{APP_NAME} (Version {VERSION})",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{APP_NAME} v{VERSION}",
        help="Display version information.",
    )
    parser.add_argument(
        "--verbose", "-v", "-d", "--debug",
        action="store_true", dest="verbose", default=False,
        help="Display extra debugging information and metrics.",
    )
    parser.add_argument(
        "--folderoutput", "-fo", dest="folderoutput",
        help="Output folder for multiple usernames.",
    )
    parser.add_argument(
        "--output", "-o", dest="output",
        help="Output file for single username.",
    )
    parser.add_argument(
        "--csv", action="store_true", dest="csv", default=False,
        help="Create CSV File.",
    )
    parser.add_argument(
        "--site", action="append", metavar="SITE_NAME", dest="site_list", default=[],
        help="Limit analysis to listed sites. Can repeat.",
    )
    parser.add_argument(
        "--json", "-j", metavar="JSON_FILE", dest="json_file", default=None,
        help="Load data from a JSON file or URL.",
    )
    parser.add_argument(
        "--timeout", action="store", metavar="TIMEOUT", dest="timeout",
        type=float, default=60,
        help="Time (in seconds) to wait for response (Default: 60)",
    )
    parser.add_argument(
        "--print-all", action="store_true", dest="print_all", default=False,
        help="Output sites where username was not found.",
    )
    parser.add_argument(
        "--print-found", action="store_true", dest="print_found", default=True,
        help="Output sites where username was found.",
    )
    parser.add_argument(
        "--no-color", action="store_true", dest="no_color", default=False,
        help="Don't color terminal output",
    )
    parser.add_argument(
        "username", nargs="+", metavar="USERNAMES", action="store",
        help="One or more usernames. Use {?} for _,-,. variants.",
    )
    parser.add_argument(
        "--local", "-l", action="store_true", default=False,
        help="Force the use of the local data.json file.",
    )
    parser.add_argument(
        "--nsfw", action="store_true", default=False,
        help="Include NSFW sites.",
    )
    parser.add_argument(
        "--txt", action="store_true", dest="output_txt", default=False,
        help="Enable creation of a txt file",
    )
    parser.add_argument(
        "--no-banner", action="store_true", default=False,
        help="Disable banner",
    )

    args = parser.parse_args()

    signal.signal(signal.SIGINT, lambda s, f: sys.exit(0))

    if args.no_color:
        global Fore, Style
        class _NoColorFore:
            RED = GREEN = YELLOW = CYAN = MAGENTA = WHITE = GRAY = RESET = ""
        class _NoColorStyle:
            BRIGHT = DIM = RESET_ALL = ""
        Fore = _NoColorFore
        Style = _NoColorStyle

    if not args.no_banner:
        print_banner()

    if args.output is not None and args.folderoutput is not None:
        print("You can only use one of the output methods.")
        sys.exit(1)

    if args.output is not None and len(args.username) != 1:
        print("You can only use --output with a single username")
        sys.exit(1)

    # Load sites
    try:
        json_file_location = args.json_file
        if not json_file_location:
            json_file_location = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
        sites = SitesInformation(json_file_location)
    except Exception as error:
        print(f"ERROR:  {error}")
        sys.exit(1)

    if not args.nsfw:
        sites.remove_nsfw_sites(do_not_remove=args.site_list)

    site_data_all = {site.name: site.information for site in sites}
    if args.site_list == []:
        site_data = site_data_all
    else:
        site_data = {}
        site_missing = []
        for site in args.site_list:
            counter = 0
            for existing_site in site_data_all:
                if site.lower() == existing_site.lower():
                    site_data[existing_site] = site_data_all[existing_site]
                    counter += 1
            if counter == 0:
                site_missing.append(f"'{site}'")
        if site_missing:
            print(f"Error: Desired sites not found: {', '.join(site_missing)}.")
        if not site_data:
            sys.exit(1)

    query_notify = QueryNotifyPrint(
        result=None, verbose=args.verbose, print_all=args.print_all
    )

    all_usernames = []
    for username in args.username:
        if check_for_parameter(username):
            for name in multiple_usernames(username):
                all_usernames.append(name)
        else:
            all_usernames.append(username)

    for username in all_usernames:
        results = sherlock(
            username,
            site_data,
            query_notify,
            proxy=None,
            timeout=args.timeout,
        )

        if args.output:
            result_file = args.output
        elif args.folderoutput:
            os.makedirs(args.folderoutput, exist_ok=True)
            result_file = os.path.join(args.folderoutput, f"{username}.txt")
        else:
            result_file = f"{username}.txt"

        if args.output_txt:
            with open(result_file, "w", encoding="utf-8") as file:
                exists_counter = 0
                for website_name in results:
                    dictionary = results[website_name]
                    if dictionary.get("status").status == QueryStatus.CLAIMED:
                        exists_counter += 1
                        file.write(dictionary["url_user"] + "\n")
                file.write(f"Total Websites Username Detected On : {exists_counter}\n")

        if args.csv:
            result_file = f"{username}.csv"
            if args.folderoutput:
                os.makedirs(args.folderoutput, exist_ok=True)
                result_file = os.path.join(args.folderoutput, result_file)

            with open(result_file, "w", newline="", encoding="utf-8") as csv_report:
                writer = csv.writer(csv_report)
                writer.writerow([
                    "username", "name", "url_main", "url_user",
                    "exists", "http_status", "response_time_s",
                ])
                for site in results:
                    if (args.print_found and not args.print_all
                            and results[site]["status"].status != QueryStatus.CLAIMED):
                        continue
                    response_time_s = results[site]["status"].query_time
                    if response_time_s is None:
                        response_time_s = ""
                    writer.writerow([
                        username, site,
                        results[site]["url_main"],
                        results[site]["url_user"],
                        str(results[site]["status"].status),
                        results[site]["http_status"],
                        response_time_s,
                    ])
        print()

    query_notify.finish()


if __name__ == "__main__":
    main()