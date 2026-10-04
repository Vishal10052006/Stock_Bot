from trading.runtime_cli import RuntimeMode, build_parser

def test_nse_modes_are_public_cli_modes():
    parser=build_parser()
    args=parser.parse_args(["--mode","nse-scan","--scan-top","10"])
    assert RuntimeMode(args.mode) is RuntimeMode.NSE_SCAN
    assert args.scan_top==10
