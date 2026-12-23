"""Three views of the same results. Each function takes the results of one file and its name, and returns text."""
from .common import summary
from .csv_matrix import csv_matrix
from .html_report import html_report
from .json_report import json_report

__all__ = ["csv_matrix", "html_report", "json_report", "summary"]
