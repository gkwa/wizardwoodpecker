import argparse
import base64
import json
import logging
import sys
import typing
import urllib.parse

TRACE_LEVEL = 5
logging.addLevelName(TRACE_LEVEL, "TRACE")


def trace(self: logging.Logger, message: str, *args: object, **kwargs: object) -> None:
    if self.isEnabledFor(TRACE_LEVEL):
        self._log(TRACE_LEVEL, message, args, **kwargs)


logging.Logger.trace = trace  # type: ignore[attr-defined]

logger = logging.getLogger(__name__)


class Decoder(typing.Protocol):
    """Protocol for value decoders."""

    def decode(self, value: str) -> str | None:
        """Attempt to decode value. Return decoded string or None if not applicable."""
        ...


class UrlDecoder:
    """Decodes URL-encoded values."""

    def decode(self, value: str) -> str | None:
        decoded = urllib.parse.unquote(value)
        if decoded != value:
            logger.debug("URL decoded '%s' -> '%s'", value, decoded)
            return decoded
        return None


class Base64Decoder:
    """Decodes base64-encoded values."""

    def decode(self, value: str) -> str | None:
        if not value or len(value) < 4 or len(value) % 4 != 0:
            return None

        try:
            decoded = base64.b64decode(value).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as e:
            logger.debug("Failed to decode base64 '%s': %s", value, e)
            return None

        if not decoded.isprintable():
            logger.debug("Decoded base64 '%s' is not printable", value)
            return None

        logger.debug("Base64 decoded '%s' -> '%s'", value, decoded)
        return decoded


class ParamParser:
    """Parses and decodes URL query parameters."""

    def __init__(self, decoders: list[Decoder]) -> None:
        self.decoders = decoders

    def decode_value(self, value: str) -> str:
        """Apply decoders in sequence until no more transformations occur."""
        result = value
        changed = True

        while changed:
            changed = False
            for decoder in self.decoders:
                decoded = decoder.decode(result)
                if decoded is not None:
                    result = decoded
                    changed = True
                    break

        return result

    def parse(self, url: str) -> dict[str, str]:
        """Parse and decode all query parameters from a URL."""
        logger.info("Parsing URL: %s", url)

        parsed = urllib.parse.urlparse(url)
        raw_params = urllib.parse.parse_qs(parsed.query)

        if not raw_params:
            logger.debug("No query parameters found")
            return {}

        decoded_params = {}
        for key, values in raw_params.items():
            decoded_key = self.decode_value(key)
            decoded_value = self.decode_value(values[0])
            decoded_params[decoded_key] = decoded_value
            logger.debug("Param: %s = %s", decoded_key, decoded_value)

        return decoded_params


class RecordProcessor:
    """Processes records and adds decoded URL parameters."""

    def __init__(self, url_fields: list[str], parser: ParamParser) -> None:
        self.url_fields = url_fields
        self.parser = parser

    def process(self, record: dict) -> dict:
        """Add decodedParams for each configured URL field."""
        result = dict(record)

        for field in self.url_fields:
            url = record.get(field, "")
            output_key = f"{field}_decodedParams"

            if not url:
                logger.warning(
                    "Record %s has no %s", record.get("id", "unknown"), field,
                )
                result[output_key] = {}
                continue

            result[output_key] = self.parser.parse(url)

        return result


def detect_format(data: str) -> str:
    """Detect input format by examining first non-whitespace character."""
    stripped = data.lstrip()
    if stripped.startswith("["):
        return "json"
    return "jsonl"


def process_jsonl(
    data: str,
    output_stream: typing.TextIO,
    processor: RecordProcessor,
) -> None:
    """Process JSONL data line by line."""
    logger.info("Processing as JSONL")
    for line in data.splitlines():
        line = line.strip()
        if not line:
            continue

        record = json.loads(line)
        processed = processor.process(record)
        output_stream.write(json.dumps(processed))
        output_stream.write("\n")
        output_stream.flush()


def process_json(
    data: str,
    output_stream: typing.TextIO,
    processor: RecordProcessor,
) -> None:
    """Process JSON array."""
    logger.info("Processing as JSON array")
    records = json.loads(data)

    if not isinstance(records, list):
        records = [records]

    output = [processor.process(r) for r in records]
    output_stream.write(json.dumps(output, indent=2))
    output_stream.write("\n")


def process_input(
    input_stream: typing.TextIO,
    output_stream: typing.TextIO,
    processor: RecordProcessor,
) -> None:
    """Auto-detect format and process input."""
    data = input_stream.read()

    if not data.strip():
        logger.warning("Empty input received")
        output_stream.write("[]\n")
        return

    fmt = detect_format(data)
    logger.debug("Detected format: %s", fmt)

    if fmt == "json":
        process_json(data, output_stream, processor)
    else:
        process_jsonl(data, output_stream, processor)


def configure_logging(verbosity: int) -> None:
    """Configure logging based on verbosity level."""
    if verbosity >= 3:
        level = TRACE_LEVEL
    elif verbosity == 2:
        level = logging.DEBUG
    elif verbosity == 1:
        level = logging.INFO
    else:
        level = logging.WARNING

    logging.basicConfig(
        level=level,
        format="%(levelname)s - %(message)s",
        stream=sys.stderr,
    )
    logger.debug(
        "Logging configured with verbosity=%d, level=%s",
        verbosity,
        logging.getLevelName(level),
    )


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Decode URL parameters from product data (auto-detects JSON/JSONL)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Increase verbosity (use -v, -vv, or -vvv)",
    )
    parser.add_argument(
        "--url-field",
        dest="url_fields",
        action="append",
        required=True,
        help="URL field(s) to parse (can be specified multiple times)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    configure_logging(args.verbose)

    decoders: list[Decoder] = [UrlDecoder(), Base64Decoder()]
    parser = ParamParser(decoders)
    processor = RecordProcessor(args.url_fields, parser)

    logger.info("Processing with url_fields=%s", args.url_fields)
    process_input(sys.stdin, sys.stdout, processor)


if __name__ == "__main__":
    main()
