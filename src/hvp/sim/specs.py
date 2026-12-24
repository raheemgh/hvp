"""Natural-language specifications for the 12 pilot tasks. They are written to be COMPLETE: every behaviour the hidden tests check is
stated here (an ambiguous spec would measure the spec, not the model). Derived line by line from the reference implementations."""

SPECS: dict[str, str] = {
    "parse_command": (
        "parse_command(text) parses a chat command. 1) Strip leading and trailing whitespace from text; if nothing is left raise ValueError. "
        "2) If the text starts with '/', remove that single slash. 3) Split what remains on whitespace; if there are no tokens raise ValueError. "
        "4) The first token is the command word; if it contains '@' keep only the part before the first '@' (a bot mention); if the command word is then empty raise ValueError. "
        "5) Return a dict {\"cmd\": <command word lowercased>, \"args\": <list of the remaining tokens, unchanged>}."),
    "normalize_phone": (
        "normalize_phone(raw, default_cc) returns a phone number as '+' followed by digits. Let digits be all the digit characters of raw (everything else is ignored). "
        "If raw, after stripping whitespace, starts with '+', the number is digits. Otherwise, if digits start with '00', the number is digits without those first two characters. "
        "Otherwise the number is default_cc (a string of digits, possibly empty) followed by digits with ALL leading zeros removed. "
        "If the number has fewer than 8 or more than 15 digits raise ValueError. Return '+' + number."),
    "paginate": (
        "paginate(items, page, size) returns one page of a list. If size < 1 or page < 1 raise ValueError. Let pages = max(1, ceil(len(items) / size)) (an empty list has 1 page). "
        "If page > pages raise ValueError. Return a dict {\"items\": the slice of items for that 1-based page, \"page\": page, \"pages\": pages, \"has_next\": page < pages}."),
    "parse_duration": (
        "parse_duration(s) converts a duration string such as '1h30m', '2d' or '45s' into a whole number of seconds. Strip the string and lowercase it; if it is then empty raise ValueError. "
        "Units: d=86400, h=3600, m=60, s=1. Each unit may appear at most once, in any order ('1m1h' is valid), and must directly follow a number made of digits. "
        "Space characters are ignored anywhere (so digits separated by spaces join into one number). Raise ValueError for: any other character, a unit with no number before it, "
        "a repeated unit, or digits at the end with no unit. '0s' is valid and gives 0; leading zeros are fine ('007s' is 7)."),
    "apply_discount": (
        "apply_discount(total, pct, cap) applies a percentage discount to an amount in integer cents. Raise ValueError if total < 0, pct < 0, pct > 100 or cap < 0. "
        "discount = (total * pct + 50) // 100 using integer arithmetic (rounds half up); if discount > cap then discount = cap. "
        "Return a dict {\"discount\": discount, \"total\": total - discount}."),
    "slots_overlap": (
        "slots_overlap(a_start, a_end, b_start, b_end) tells whether two time slots overlap. Slots are half-open intervals [start, end). "
        "If a_start >= a_end or b_start >= b_end raise ValueError. Otherwise return True exactly when a_start < b_end and b_start < a_end (slots that only touch do not overlap), else False."),
    "token_bucket": (
        "token_bucket(tokens, last_ts, now, rate, capacity, cost) is a rate-limiter step. Raise ValueError if now < last_ts, cost <= 0, capacity <= 0 or rate < 0. "
        "Let refilled = min(capacity, tokens + (now - last_ts) * rate). If refilled >= cost return the list [True, refilled - cost, now]; otherwise return [False, refilled, now]."),
    "extract_order_id": (
        "extract_order_id(text) finds the first order id in a message. Convert text to upper case and search it with the regular expression \\bORD-(\\d{4,10})\\b "
        "(so matching is case-insensitive, the id must start at a word boundary and have 4 to 10 digits not followed by another word character). "
        "If there is no match return None. Otherwise return 'ORD-' followed by the digits with leading zeros removed and then left-padded with zeros to at least 4 digits "
        "('ord-000123' gives 'ORD-0123'; 'ORD-0000' gives 'ORD-0000')."),
    "chunk_message": (
        "chunk_message(text, limit) splits a long message into chunks of at most limit characters, greedily, on whitespace-separated words. If limit < 1 raise ValueError. "
        "Work through text.split(): keep a current chunk (initially empty). A word longer than limit is hard-split: first flush the current chunk (if any) into the result, "
        "then emit pieces of exactly limit characters as their own chunks while the remaining part is longer than limit; the remaining part (at most limit characters) then becomes the current chunk. "
        "Otherwise, if the current chunk is empty the word becomes the current chunk; else if current + ' ' + word fits within limit append it; else flush the current chunk and start a new one with the word. "
        "At the end flush the current chunk if it is not empty. Return the list of chunks (empty or whitespace-only text gives [])."),
    "luhn_valid": (
        "luhn_valid(s) returns True or False (it never raises). s may contain only digits, spaces and hyphens; any other character gives False. "
        "The number of digits must be between 12 and 19 inclusive, otherwise False. Luhn check: from the rightmost digit moving left, double every second digit "
        "(the 2nd, 4th, ... from the right); if a doubled value is greater than 9 subtract 9; sum all the digits; the number is valid exactly when the sum is divisible by 10."),
    "rank_leaderboard": (
        "rank_leaderboard(scores) ranks players. scores is a list of [name, score] pairs. Sort by score descending and, for equal scores, by name ascending (plain string comparison, case-sensitive). "
        "Assign competition ranks (1, 2, 2, 4): players with the same score share the rank of the first of them, and the rank after a tie skips accordingly "
        "(rank = 1-based position of the first player with that score). Return a list of [rank, name, score] in sorted order."),
    "split_bill": (
        "split_bill(total, n) splits an amount of integer cents among n people. Raise ValueError if n < 1 or total < 0. Return a list of n integers that sums to total and is as even as possible: "
        "base = total // n; the first (total % n) entries are base + 1 and the remaining entries are base."),
}
