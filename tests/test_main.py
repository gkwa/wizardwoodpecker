import io
import json

import pytest

import main


class TestUrlDecoder:
    def test_decodes_url_encoded_value(self) -> None:
        decoder = main.UrlDecoder()
        result = decoder.decode("yellow%20onion")
        assert result == "yellow onion"

    def test_returns_none_for_plain_value(self) -> None:
        decoder = main.UrlDecoder()
        result = decoder.decode("yellow onion")
        assert result is None


class TestBase64Decoder:
    def test_decodes_base64_value(self) -> None:
        decoder = main.Base64Decoder()
        result = decoder.decode("eWVsbG93IG9uaW9u")
        assert result == "yellow onion"

    def test_returns_none_for_invalid_base64(self) -> None:
        decoder = main.Base64Decoder()
        result = decoder.decode("not-base64!")
        assert result is None

    def test_returns_none_for_short_value(self) -> None:
        decoder = main.Base64Decoder()
        result = decoder.decode("abc")
        assert result is None


class TestParamParser:
    @pytest.fixture
    def parser(self) -> main.ParamParser:
        decoders: list[main.Decoder] = [main.UrlDecoder(), main.Base64Decoder()]
        return main.ParamParser(decoders)

    def test_parses_url_encoded_params(self, parser: main.ParamParser) -> None:
        url = "https://www.walmart.com/search?q=yellow%20onion"
        result = parser.parse(url)
        assert result == {"q": "yellow onion"}

    def test_parses_base64_encoded_params(self, parser: main.ParamParser) -> None:
        url = (
            "https://seattle.lamsseafood.com/search?filter%5Betext%5D=eWVsbG93IG9uaW9u"
        )
        result = parser.parse(url)
        assert result == {"filter[etext]": "yellow onion"}

    def test_parses_multiple_params(self, parser: main.ParamParser) -> None:
        url = "https://example.com/search?q=test&page=1"
        result = parser.parse(url)
        assert result == {"q": "test", "page": "1"}

    def test_returns_empty_dict_for_no_params(self, parser: main.ParamParser) -> None:
        url = "https://example.com/search"
        result = parser.parse(url)
        assert result == {}


class TestRecordProcessor:
    @pytest.fixture
    def processor(self) -> main.RecordProcessor:
        decoders: list[main.Decoder] = [main.UrlDecoder(), main.Base64Decoder()]
        parser = main.ParamParser(decoders)
        return main.RecordProcessor(["parentPageUrl"], parser)

    def test_processes_walmart_record(self, processor: main.RecordProcessor) -> None:
        record = {
            "id": 5127,
            "text": "Onion Yellow Sweet Spanish",
            "parentPageUrl": "https://www.walmart.com/search?q=yellow%20onion",
            "site": "WALMART",
        }
        result = processor.process(record)

        assert result["id"] == 5127
        assert result["parentPageUrl_decodedParams"] == {"q": "yellow onion"}

    def test_processes_lams_seafood_record(
        self, processor: main.RecordProcessor,
    ) -> None:
        record = {
            "id": 5130,
            "text": "$0.39 / lb Onion - Yellow Add to cart",
            "parentPageUrl": "https://seattle.lamsseafood.com/search?filter%5Betext%5D=eWVsbG93IG9uaW9u&filter%5Bwidget%5D=1",
            "site": "LAMS SEAFOOD",
        }
        result = processor.process(record)

        assert result["id"] == 5130
        assert result["parentPageUrl_decodedParams"] == {
            "filter[etext]": "yellow onion",
            "filter[widget]": "1",
        }

    def test_handles_missing_url_field(self, processor: main.RecordProcessor) -> None:
        record = {"id": 1, "text": "test"}
        result = processor.process(record)

        assert result["parentPageUrl_decodedParams"] == {}


class TestDetectFormat:
    def test_detects_json_array(self) -> None:
        data = '[{"id": 1}]'
        assert main.detect_format(data) == "json"

    def test_detects_json_array_with_whitespace(self) -> None:
        data = '  \n  [{"id": 1}]'
        assert main.detect_format(data) == "json"

    def test_detects_jsonl(self) -> None:
        data = '{"id": 1}\n{"id": 2}'
        assert main.detect_format(data) == "jsonl"


class TestProcessInput:
    @pytest.fixture
    def processor(self) -> main.RecordProcessor:
        decoders: list[main.Decoder] = [main.UrlDecoder(), main.Base64Decoder()]
        parser = main.ParamParser(decoders)
        return main.RecordProcessor(["parentPageUrl"], parser)

    def test_processes_json_array(self, processor: main.RecordProcessor) -> None:
        input_data = json.dumps([
            {
                "id": 5127,
                "parentPageUrl": "https://www.walmart.com/search?q=yellow%20onion",
            },
        ])
        input_stream = io.StringIO(input_data)
        output_stream = io.StringIO()

        main.process_input(input_stream, output_stream, processor)

        output_stream.seek(0)
        result = json.loads(output_stream.read())

        assert len(result) == 1
        assert result[0]["parentPageUrl_decodedParams"] == {"q": "yellow onion"}

    def test_processes_jsonl(self, processor: main.RecordProcessor) -> None:
        input_data = '{"id": 5127, "parentPageUrl": "https://www.walmart.com/search?q=yellow%20onion"}'
        input_stream = io.StringIO(input_data)
        output_stream = io.StringIO()

        main.process_input(input_stream, output_stream, processor)

        output_stream.seek(0)
        result = json.loads(output_stream.read().strip())

        assert result["parentPageUrl_decodedParams"] == {"q": "yellow onion"}

    def test_handles_empty_input(self, processor: main.RecordProcessor) -> None:
        input_stream = io.StringIO("")
        output_stream = io.StringIO()

        main.process_input(input_stream, output_stream, processor)

        output_stream.seek(0)
        result = json.loads(output_stream.read())
        assert result == []
