"""JSON-lines worker for static completion; never receives application objects."""

import json
import os
import sys

PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(PACKAGE_ROOT)
VENDOR_PATH = os.path.join(PACKAGE_ROOT, 'vendor')
sys.path[:0] = [VENDOR_PATH, PROJECT_ROOT]

from multi_script_editor.core.autocomplete_provider import AutocompleteProvider


def main():
    provider = AutocompleteProvider()
    completion_id = None
    completions = []
    for line in sys.stdin:
        request = json.loads(line)
        try:
            if request['kind'] == 'complete':
                completions = provider.get_completions(
                    **request['arguments'], static_only=True)
                completion_id = request['id']
                result = [dict(
                    name=item.name, complete=item.complete, comp_type=item.type,
                    prefix_length=item.prefix_length, end_char=item.end_char,
                ) for item in completions]
            elif request['kind'] == 'doc':
                result = (
                    completions[request['index']].docstring()[:803]
                    if request['completion_id'] == completion_id else ''
                )
            else:
                raise ValueError('Unknown autocomplete request')
            response = dict(id=request['id'], result=result)
        except Exception as error:
            response = dict(id=request['id'], error=str(error))
        sys.stdout.write(json.dumps(response, ensure_ascii=True) + '\n')
        sys.stdout.flush()


if __name__ == '__main__':
    main()
