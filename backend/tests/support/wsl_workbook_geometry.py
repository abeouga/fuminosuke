from __future__ import annotations


def fods(width="0.389in", height="0.25in", repeat="3", visibility="visible"):
    return f'''<office:document
        xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
        xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
        xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0">
      <office:automatic-styles>
        <style:style style:name="co1"><style:table-column-properties
          style:column-width="{width}"/></style:style>
        <style:style style:name="ro1"><style:table-row-properties
          style:row-height="{height}"/></style:style>
      </office:automatic-styles>
      <office:body><office:spreadsheet><table:table table:name="Sample">
        <table:table-column-group><table:table-column table:style-name="co1"
          table:number-columns-repeated="{repeat}" table:visibility="{visibility}"/>
        </table:table-column-group>
        <table:table-row table:style-name="ro1" table:number-rows-repeated="20"/>
      </table:table></office:spreadsheet></office:body></office:document>'''.encode()
