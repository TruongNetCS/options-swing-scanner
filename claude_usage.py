def extract_token_usage(response):
    """
    Extract Anthropic token usage from a
    Messages API response.

    thinking_tokens are already included
    inside output_tokens and therefore are
    NOT added again to total_tokens.
    """

    usage = getattr(
        response,
        "usage",
        None
    )


    if usage is None:

        return {
            "input_tokens": 0,
            "cache_creation_tokens": 0,
            "cache_read_tokens": 0,
            "total_input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "total_tokens": 0
        }


    input_tokens = (
        getattr(
            usage,
            "input_tokens",
            0
        )
        or 0
    )


    cache_creation_tokens = (
        getattr(
            usage,
            "cache_creation_input_tokens",
            0
        )
        or 0
    )


    cache_read_tokens = (
        getattr(
            usage,
            "cache_read_input_tokens",
            0
        )
        or 0
    )


    output_tokens = (
        getattr(
            usage,
            "output_tokens",
            0
        )
        or 0
    )


    # ==========================================
    # THINKING TOKEN BREAKDOWN
    # ==========================================

    thinking_tokens = 0


    output_details = getattr(
        usage,
        "output_tokens_details",
        None
    )


    if output_details is not None:

        thinking_tokens = (
            getattr(
                output_details,
                "thinking_tokens",
                0
            )
            or 0
        )


    # ==========================================
    # TOTALS
    # ==========================================

    total_input_tokens = (
        input_tokens
        + cache_creation_tokens
        + cache_read_tokens
    )


    total_tokens = (
        total_input_tokens
        + output_tokens
    )


    return {

        "input_tokens":
            input_tokens,

        "cache_creation_tokens":
            cache_creation_tokens,

        "cache_read_tokens":
            cache_read_tokens,

        "total_input_tokens":
            total_input_tokens,

        "output_tokens":
            output_tokens,

        "thinking_tokens":
            thinking_tokens,

        "total_tokens":
            total_tokens
    }