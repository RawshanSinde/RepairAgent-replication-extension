import subprocess
import os
import argparse
import shutil
import sys

def checkout_project(project_name, version):
    write_to = os.path.join("auto_gpt_workspace", "{}_{}_buggy".format(project_name.lower(), version))
    command = f'defects4j checkout -p {project_name} -v {version}b -w {write_to}'

    # Execute the command
    try:
        if os.path.exists(write_to):
            shutil.rmtree(write_to)

        result = subprocess.run(command, shell=True, check=False, text=True, capture_output=True)
        if result.returncode != 0:
            print(f"Checkout failed with error: {result.stderr or result.stdout}")
            return False

        required_files = [".defects4j.config", "defects4j.build.properties"]
        missing_files = [name for name in required_files if not os.path.exists(os.path.join(write_to, name))]
        if missing_files:
            print(f"Checkout failed validation, missing files in {write_to}: {', '.join(missing_files)}")
            return False

        print("Checkout completed successfully!")
        return True
    except subprocess.CalledProcessError as e:
        print(f"Checkout failed with error: {e}")
        return False


parser = argparse.ArgumentParser()
parser.add_argument("project")
parser.add_argument("index")
args = parser.parse_args()

sys.exit(0 if checkout_project(args.project, args.index) else 1)
