# HexDravik

**Find usernames across 400+ social networks.**

HexDravik is a lightweight, dependency-free username footprint checker.

> Inspired by Sherlock. Built with urllib only.

## Installation

git clone https://github.com/YOUR_USERNAME/hexdravik.git
cd hexdravik
python -c "import urllib.request; open('data.json','wb').write(urllib.request.urlopen('https://raw.githubusercontent.com/sherlock-project/sherlock/master/sherlock_project/resources/data.json').read())"
python hexdravik.py username

## Usage

python hexdravik.py ____rajaaa____
python hexdravik.py ____rajaaa____ --site Instagram --site Facebook
python hexdravik.py ____rajaaa____ --print-all

## License

MIT
