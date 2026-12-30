import octoprint.plugin


class JobButtonColorsPlugin(octoprint.plugin.AssetPlugin):
    def get_assets(self):
        return {"css": ["css/job_button_colors.css"]}


__plugin_name__ = "Job Button Colors"
__plugin_version__ = "1.0.0"
__plugin_description__ = "Gray Print, yellow Pause and red Cancel while a job is running"
__plugin_pythoncompat__ = ">=3.7,<4"
__plugin_implementation__ = JobButtonColorsPlugin()
