#!/usr/bin/env python3
"""Bind existing Platform model-specific capture rows to confirmed evidence.

Reuse the actual checked-out Platform matrix parser, never re-run a camera
or replace its accepted startup-buffer policy with a second implementation.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / 'qemu/hw/arm/fixtures/confirmed'
FIXTURE = FIXTURES/'chamber-capture-matrix.json'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def assess(matrix, fixture, shard, logs, image_digest):
    require(shard.get('sha256')==image_digest,'matrix image digest mismatch')
    records=shard.get('cases')
    require(isinstance(records,list),'invalid matrix result rows')
    capture=fixture['capture']
    output=[]
    for case in fixture['cases']:
        name=case['fixture_id']
        profile=FIXTURES/case['profile']
        require(profile.is_file(),'missing frozen profile '+name)
        metadata=json.loads(profile.read_text())
        require(metadata.get('status')=='confirmed' and
                metadata.get('fixture_id')==name,'incorrect fixture identity '+name)
        selectors={'model':case['model'],'panel':case['panel'],'host':'chamber',
                   'mode':case['mode']}
        matches=[row for row in records if all(row.get(k)==v for k,v in selectors.items())]
        require(len(matches)==1,'missing or duplicate capture row '+name)
        row=matches[0]
        file=logs/(f'{case["model"]}-{case["panel"]}-chamber-{case["mode"]}.log')
        serial_digest=digest(file)
        require(row.get('image_sha256')==image_digest and
                row.get('serial_sha256')==serial_digest,
                'unbound or mismatched candidate serial receipt '+name)
        text=file.read_text(errors='replace')
        require(re.findall(r'Machine model: ([^\r\n]+)',text)==[case['kernel_model']],
                'wrong actual guest model '+name)
        require(set(re.findall(r'k2-panel-enabled=(\S+)',text))=={case['panel']},
                'wrong actual panel selection '+name)
        mmio=capture['controller']
        buses=re.findall(rf'ehci-platform {mmio}\.usb: new USB bus registered, assigned bus number (\d+)',text)
        require(len(buses)==1,'wrong or missing camera controller '+name)
        route=f'{buses[0]}-{capture["port"]}:1.0'
        vid=re.escape(capture['synthetic_vid_pid'])
        require(len(re.findall(rf'uvcvideo {route}: Found UVC [^\r\n]+\({vid}\)',text))==1,
                'wrong synthetic camera identity or physical port '+name)
        fmt=f'{capture["format"]} {case["width"]}x{case["height"]} 1/{capture["fps"]}'
        require(text.count(fmt)==1,'wrong actual captured format '+name)
        # Use the same current Platform parser which produced the candidate
        # row and accepts only the one bounded startup transient. No retry.
        errors=matrix.stream_errors(text,'chamber',case['mode'],case['model']!='Plus')
        warning=errors==[matrix.STARTUP]
        require(errors==[] or warning,'capture parser rejected '+name+': '+str(errors))
        require(row.get('status')==('WARN' if warning else 'PASS')
                and row.get('startup_warning') is warning and row.get('errors')==[],
                'matrix row and actual capture log disagree '+name)
        totals=re.findall(matrix.CAPTURE_TOTAL+r'\r?(?:\n|$)',text)
        require(len(totals)==1,'missing or duplicate capture total '+name)
        total,clean,errors,startup,gaps=map(int,totals[0])
        require(clean==capture['clean_frames'] and total==clean+int(warning)
                and errors==0 and startup==int(warning) and gaps==0,
                'capture total does not satisfy contract '+name)
        output.append({'fixture_id':name,'physical_profile_sha256':digest(profile),
                       'image_sha256':image_digest,'case':selectors,
                       'actual_model':case['kernel_model'],'format':fmt,
                       'controller':mmio,'port':capture['port'],
                       'synthetic_vid_pid':capture['synthetic_vid_pid'],
                       'physical_transfer':case['physical_transfer'],
                       'synthetic_transport':case['mode'],
                       'total_frames':total,'clean_frames':clean,
                       'errors':errors,'startup_warning':warning,
                       'sequence_gaps':gaps,'status':row['status'],
                       'serial_sha256':serial_digest})
    return output


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--matrix',type=Path,required=True,
                   help='Actual current Platform matrix.py used to obtain the results')
    p.add_argument('--results',type=Path,required=True,help='Exact chamber or merged results JSON')
    p.add_argument('--logs',type=Path,required=True)
    p.add_argument('--image',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    module_path=args.matrix.resolve()
    spec=importlib.util.spec_from_file_location('platform_chamber_matrix',module_path)
    matrix=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(matrix)
    fixture=json.loads(FIXTURE.read_text())
    shard=json.loads(args.results.read_text())
    image_digest=digest(args.image)
    cases=assess(matrix,fixture,shard,args.logs,image_digest)
    receipt={'image_sha256':image_digest,'matrix_source_sha256':digest(module_path),
             'matrix_results_sha256':digest(args.results),'fixture_manifest_sha256':digest(FIXTURE),
             'cases':cases}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt,indent=2))


if __name__=='__main__':
    main()
