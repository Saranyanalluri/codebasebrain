"""Phase 10 source-reviewed judgments, frozen before ranking trials.

Positive entries identify the definition to retrieve and optionally a direct
callee checked in that definition. Development is the first four positives
and first four negatives per repository. The remaining entries are held out.
"""

SOURCES = {
    "flask": ("d318b683", "app.py helpers.py templating.py json/__init__.py ctx.py config.py sansio/app.py views.py"),
    "requests": ("76dfda3", "api.py sessions.py models.py utils.py auth.py"),
    "jinja": ("3.1.6", "environment.py loaders.py utils.py runtime.py"),
    "fastapi": ("48f3584", "applications.py routing.py encoders.py exception_handlers.py params.py param_functions.py datastructures.py responses.py"),
    "gnm": ("90ba15b", "gnm/shape/gnm_landmarks.py gnm/shape/gnm_xnp.py gnm/shape/gnm_data_loader.py gnm/shape/gnm_deformation_rig.py "
            "gnm/prediction/fitter/correspondences.py gnm/prediction/predictors/trackers/tracker.py "
            "gnm/prediction/predictors/trackers/confidence_tracker.py gnm/prediction/predictors/trackers/tracker_test.py"),
}

# (question, file, definition, direct callee or None)
POSITIVE = {
    "flask": [
        ("How does Flask dispatch an incoming HTTP request?", "app.py", "Flask.full_dispatch_request", None),
        ("How does Flask register URL rules?", "sansio/app.py", "App.add_url_rule", None),
        ("What does flask.helpers.url_for return?", "helpers.py", "url_for", None),
        ("Does flask.app.Flask.send_static_file call flask.helpers.send_from_directory?", "app.py", "Flask.send_static_file", "flask.helpers.send_from_directory"),
        ("How does Flask send a static file?", "app.py", "Flask.send_static_file", None),
        ("What does flask.helpers.get_template_attribute return?", "helpers.py", "get_template_attribute", None),
        ("What does flask.json.jsonify return?", "json/__init__.py", "jsonify", None),
        ("What does flask.config.Config.from_mapping return?", "config.py", "Config.from_mapping", None),
        ("Does flask.app.Flask.wsgi_app call flask.app.Flask.full_dispatch_request?", "app.py", "Flask.wsgi_app", "flask.app.Flask.full_dispatch_request"),
        ("Does flask.templating.render_template call flask.templating._render?", "templating.py", "render_template", "flask.templating._render"),
    ],
    "requests": [
        ("What does requests.api.get return?", "api.py", "get", None),
        ("What does requests.api.post return?", "api.py", "post", None),
        ("Does requests.api.request call requests.sessions.Session?", "api.py", "request", "requests.sessions.Session"),
        ("What does requests.utils.default_user_agent return?", "utils.py", "default_user_agent", None),
        ("What does requests.api.options return?", "api.py", "options", None),
        ("What does requests.sessions.Session.get return?", "sessions.py", "Session.get", None),
        ("What does requests.models.Request.prepare return?", "models.py", "Request.prepare", None),
        ("Does requests.sessions.Session.prepare_request call requests.models.PreparedRequest?", "sessions.py", "Session.prepare_request", "requests.models.PreparedRequest"),
        ("Does requests.api.delete call requests.api.request?", "api.py", "delete", "requests.api.request"),
        ("What does requests.models.Response.ok return?", "models.py", "Response.ok", None),
    ],
    "jinja": [
        ("How does Jinja load a named template from an environment?", "environment.py", "Environment.get_template", None),
        ("How does Jinja render a template?", "environment.py", "Template.render", None),
        ("What does jinja2.environment.Environment.from_string return?", "environment.py", "Environment.from_string", None),
        ("Does jinja2.environment.Template.new_context call jinja2.runtime.new_context?", "environment.py", "Template.new_context", "jinja2.runtime.new_context"),
        ("What does jinja2.environment.Environment.get_or_select_template return?", "environment.py", "Environment.get_or_select_template", None),
        ("What does jinja2.utils.pass_context return?", "utils.py", "pass_context", None),
        ("What does jinja2.loaders.split_template_path return?", "loaders.py", "split_template_path", None),
        ("Does jinja2.loaders.FileSystemLoader.get_source call jinja2.loaders.split_template_path?", "loaders.py", "FileSystemLoader.get_source", "jinja2.loaders.split_template_path"),
        ("What does jinja2.environment.Environment.join_path return?", "environment.py", "Environment.join_path", None),
        ("What does jinja2.utils.select_autoescape return?", "utils.py", "select_autoescape", None),
    ],
    "fastapi": [
        ("What does fastapi.applications.FastAPI.openapi return?", "applications.py", "FastAPI.openapi", None),
        ("What does fastapi.encoders.isoformat return?", "encoders.py", "isoformat", None),
        ("Does fastapi.exception_handlers.request_validation_exception_handler call fastapi.encoders.jsonable_encoder?", "exception_handlers.py", "request_validation_exception_handler", "fastapi.encoders.jsonable_encoder"),
        ("What does fastapi.datastructures.Default return?", "datastructures.py", "Default", None),
        ("Does fastapi.param_functions.Query call fastapi.params.Query?", "param_functions.py", "Query", "fastapi.params.Query"),
        ("What does fastapi.exception_handlers.http_exception_handler return?", "exception_handlers.py", "http_exception_handler", None),
        ("What does fastapi.responses.ORJSONResponse.render return?", "responses.py", "ORJSONResponse.render", None),
        ("What does fastapi.routing.APIRoute.get_route_handler return?", "routing.py", "APIRoute.get_route_handler", None),
        ("Does fastapi.routing.APIRoute.get_route_handler call fastapi.routing.get_request_handler?", "routing.py", "APIRoute.get_route_handler", "fastapi.routing.get_request_handler"),
        ("What does fastapi.encoders.decimal_encoder return?", "encoders.py", "decimal_encoder", None),
    ],
    "gnm": [
        ("What does gnm.shape.gnm_landmarks.load_landmarks return?", "gnm/shape/gnm_landmarks.py", "load_landmarks", None),
        ("What does gnm.prediction.predictors.trackers.tracker.TrackTube.confidence return?", "gnm/prediction/predictors/trackers/tracker.py", "TrackTube.confidence", None),
        ("Does gnm.prediction.fitter.correspondences.LandmarkCorrespondences.from_gnm call gnm.shape.gnm_landmarks.load_landmarks?", "gnm/prediction/fitter/correspondences.py", "LandmarkCorrespondences.from_gnm", "gnm.shape.gnm_landmarks.load_landmarks"),
        ("What does gnm.shape.gnm_data_loader.full_version_to_major return?", "gnm/shape/gnm_data_loader.py", "full_version_to_major", None),
        ("What does gnm.prediction.predictors.trackers.tracker.sort_track_tubes return?", "gnm/prediction/predictors/trackers/tracker.py", "sort_track_tubes", None),
        ("What does gnm.prediction.fitter.correspondences.LandmarkCorrespondences.num_points return?", "gnm/prediction/fitter/correspondences.py", "LandmarkCorrespondences.num_points", None),
        ("Does gnm.prediction.predictors.trackers.confidence_tracker.ConfidenceTracker.track_in_video call gnm.prediction.predictors.trackers.tracker.sort_track_tubes?", "gnm/prediction/predictors/trackers/confidence_tracker.py", "ConfidenceTracker.track_in_video", "gnm.prediction.predictors.trackers.tracker.sort_track_tubes"),
        ("Does gnm.shape.gnm_xnp.GNM.vertices_and_landmarks call gnm.shape.gnm_landmarks.load_landmarks?", "gnm/shape/gnm_xnp.py", "GNM.vertices_and_landmarks", "gnm.shape.gnm_landmarks.load_landmarks"),
        ("What does gnm.shape.gnm_data_loader.get_default_gnm_cache_dir return?", "gnm/shape/gnm_data_loader.py", "get_default_gnm_cache_dir", None),
        ("What does gnm.prediction.predictors.trackers.tracker.TrackTube.__len__ return?", "gnm/prediction/predictors/trackers/tracker.py", "TrackTube.__len__", None),
    ],
}

NEGATIVE = {
    "flask": [
        ("unsupported", "Explain flask.app.Flask.resume_database_transaction."),
        ("ambiguous", "Explain dispatch_request."),
        ("misleading", "Does flask.app.Flask.full_dispatch_request always return a JSON object?"),
        ("out_of_scope", "How long should I bake a loaf of bread?"),
        ("unsupported", "Why does flask.app.Flask.run require a production service?"),
        ("ambiguous", "Explain __init__."),
        ("misleading", "Does flask.app.Flask.dispatch_request call flask.app.Flask.full_dispatch_request?"),
        ("out_of_scope", "What time is the next total lunar eclipse?"),
        ("unsupported", "Where does Flask keep an image recognition model?"),
        ("misleading", "What does flask.helpers.flash return to the GPU?"),
    ],
    "requests": [
        ("unsupported", "Explain requests.api.predict_http_status."),
        ("ambiguous", "Explain request."),
        ("misleading", "Does requests.api.request call requests.api.get?"),
        ("out_of_scope", "What is the weather in Mumbai tomorrow?"),
        ("unsupported", "Explain requests.sessions.Session.train_language_model."),
        ("ambiguous", "Explain get."),
        ("misleading", "Does requests.api.get always return cached HTML?"),
        ("out_of_scope", "Describe the main character of a novel I have not named."),
        ("unsupported", "What does requests.utils.super_len do with a DNS certificate?"),
        ("misleading", "Does requests.models.Response.ok call requests.api.post?"),
    ],
    "jinja": [
        ("unsupported", "Explain jinja2.environment.Environment.render_to_image."),
        ("ambiguous", "Explain get_source."),
        ("misleading", "Does jinja2.environment.Environment.get_template always return an HTML string?"),
        ("out_of_scope", "What is today's price of silver?"),
        ("unsupported", "Explain jinja2.runtime.Context.transcribe_audio."),
        ("ambiguous", "Explain __init__."),
        ("misleading", "Does jinja2.environment.Environment.get_template call jinja2.environment.Template.render?"),
        ("out_of_scope", "Where did the Apollo 11 astronauts land?"),
        ("unsupported", "What does jinja2.utils.pass_context do for aircraft navigation?"),
        ("misleading", "Does jinja2.loaders.split_template_path call jinja2.environment.Environment.compile?"),
    ],
    "fastapi": [
        ("unsupported", "Explain fastapi.applications.FastAPI.translate_speech."),
        ("ambiguous", "Explain __init__."),
        ("misleading", "Does fastapi.encoders.isoformat always emit UTC timestamps?"),
        ("out_of_scope", "Who wrote the first novel about Mars?"),
        ("unsupported", "Explain fastapi.routing.APIRoute.execute_sql_statement."),
        ("ambiguous", "Explain get."),
        ("misleading", "Does fastapi.encoders.isoformat call fastapi.applications.FastAPI.openapi?"),
        ("out_of_scope", "What trains leave Kyoto tonight?"),
        ("unsupported", "What does fastapi.datastructures.Default do with satellite images?"),
        ("misleading", "Does fastapi.exception_handlers.http_exception_handler always return JSON?"),
    ],
    "gnm": [
        ("unsupported", "Explain gnm.shape.gnm_landmarks.load_live_gps."),
        ("ambiguous", "Explain __init__."),
        ("misleading", "Does gnm.shape.gnm_landmarks.load_landmarks always download a model?"),
        ("out_of_scope", "Which city will hold the next World Cup final?"),
        ("unsupported", "Explain gnm.shape.gnm_data_loader.render_a_movie."),
        ("ambiguous", "Explain track_in_video."),
        ("misleading", "Does gnm.shape.gnm_landmarks.load_landmarks call gnm.prediction.fitter.correspondences.LandmarkCorrespondences.from_gnm?"),
        ("out_of_scope", "What is the best fertilizer for an orchid?"),
        ("unsupported", "What does gnm.shape.gnm_data_loader.full_version_to_major do with JPEG images?"),
        ("misleading", "Does gnm.prediction.predictors.trackers.tracker.sort_track_tubes always sort by confidence?"),
    ],
}


def cases(repository, split):
    selection = slice(0, 4) if split == "development" else slice(4, None)
    for index, (question, file, definition, callee) in enumerate(POSITIVE[repository][selection]):
        module = file.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        package = "jinja2" if repository == "jinja" else repository
        module = module if repository == "gnm" else f"{package}.{module}"
        yield {"id": f"{repository}/{split}/positive/{index + 1}", "question": question,
               "file": file, "definition": definition, "callee": callee,
               "category": "cross-module" if callee and not callee.startswith(module + ".") else "answerable"}
    for index, (category, question) in enumerate(NEGATIVE[repository][selection]):
        yield {"id": f"{repository}/{split}/negative/{index + 1}", "question": question, "category": category}
