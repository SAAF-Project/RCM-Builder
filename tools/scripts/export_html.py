import argparse
import json
import sys
from pathlib import Path

import markdown

_SCRIPTS_DIR = Path(__file__).parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from rcm_builder import to_markdown_table  # noqa: E402


def get_risk_color(score: float) -> str:
    if score <= 9:
        return '#27ae60'
    if score <= 15:
        return '#f39c12'
    return '#e74c3c'


def get_control_color(reliability: str) -> str:
    mapping = {
        'Reliable': '#27ae60',
        'Partially Reliable': '#f39c12',
        'Unreliable': '#e74c3c',
        'Not Assessed': '#95a5a6',
    }
    return mapping.get(reliability, '#95a5a6')


def main() -> None:
    parser = argparse.ArgumentParser(description='Export RCM JSON to styled HTML')
    parser.add_argument('--input-json', default='outputs/rcm_output.json', help='Input RCM JSON path')
    parser.add_argument('--output-html', default='outputs/rcm_output.html', help='Output HTML path')
    parser.add_argument('--title', default='Risk Control Matrix', help='HTML title')
    args = parser.parse_args()

    input_path = Path(args.input_json)
    output_path = Path(args.output_html)
    rcm_data = json.loads(input_path.read_text())

    markdown_table = to_markdown_table(rcm_data)
    html_table = markdown.markdown(markdown_table, extensions=['tables'])
    html_table = html_table.replace('<td>', '<td style="font-size:11px;vertical-align:top;">')
    html_table = html_table.replace('<th>', '<th style="background-color:#2c3e50;color:white;">')

    for risk in rcm_data.get('risks', []):
        stage2 = risk.get('stage2', {})
        stage3 = risk.get('stage3', {})
        inherent = stage2.get('inherent_risk_score')
        final = stage3.get('final_residual_risk')
        if inherent is not None:
            html_table = html_table.replace(
                f'>{inherent}<',
                f' style="background-color:{get_risk_color(float(inherent))};color:white;font-weight:bold;">{inherent}<',
                1,
            )
        if final is not None:
            html_table = html_table.replace(
                f'>{final}<',
                f' style="background-color:{get_risk_color(float(final))};color:white;font-weight:bold;">{final}<',
                1,
            )

        for assessment in stage3.get('controls_it_assessment', []):
            reliability = assessment.get('control_reliability')
            if reliability:
                html_table = html_table.replace(
                    f'>{reliability}<',
                    f' style="background-color:{get_control_color(reliability)};color:white;font-weight:bold;">{reliability}<',
                    1,
                )

    html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>{args.title}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 32px; background-color: #f5f6fa; }}
        h1 {{ color: #2c3e50; }}
        .legend {{ margin-bottom: 20px; padding: 15px; background: white; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.1); }}
        .legend span {{ display: inline-block; padding: 5px 15px; margin-right: 12px; border-radius: 4px; color: white; font-weight: bold; font-size: 12px; }}
        table {{ border-collapse: collapse; width: 100%; background: white; box-shadow: 0 2px 5px rgba(0,0,0,0.1); border-radius: 8px; overflow: hidden; }}
        th, td {{ border: 1px solid #e0e0e0; padding: 10px; text-align: left; }}
        th {{ background-color: #2c3e50; color: white; font-weight: bold; position: sticky; top: 0; }}
        tr:nth-child(even) {{ background-color: #f8f9fa; }}
        tr:hover {{ background-color: #e8f4f8; }}
    </style>
</head>
<body>
    <h1>{args.title}</h1>
    <div class="legend">
        <strong>Risk Score:</strong>
        <span style="background-color:#27ae60;">Low (1-9)</span>
        <span style="background-color:#f39c12;">Medium (10-15)</span>
        <span style="background-color:#e74c3c;">High (16-25)</span>
        <br><br>
        <strong>Control Reliability:</strong>
        <span style="background-color:#27ae60;">Reliable</span>
        <span style="background-color:#f39c12;">Partially Reliable</span>
        <span style="background-color:#e74c3c;">Unreliable</span>
        <span style="background-color:#95a5a6;">Not Assessed</span>
    </div>
    {html_table}
</body>
</html>"""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html)
    print(f'HTML written to: {output_path}')


if __name__ == '__main__':
    main()
