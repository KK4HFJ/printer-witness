from setuptools import setup

setup(
    name="OctoPrint-JobButtonColors",
    version="1.0.0",
    description="Gray Print, yellow Pause and red Cancel while a job is running",
    author="KK4HFJ",
    license="MIT",
    packages=["octoprint_job_button_colors"],
    package_data={"octoprint_job_button_colors": ["static/css/*.css"]},
    include_package_data=True,
    zip_safe=False,
    python_requires=">=3.7,<4",
    entry_points={"octoprint.plugin": ["job_button_colors = octoprint_job_button_colors"]},
)
