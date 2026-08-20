class DataLoader:
    def __init__(self, data_source):
        self.data_source = data_source

    # load from json files for local test
    # load from real DB for prod

    def load_data(self):
        with open(self.data_source, "r") as file:
            data = json.load(file)
        return data

    def load_user_data(self):
        user_data_source = "path/to/user_data.json"
        with open(user_data_source, "r") as file:
            user_data = json.load(file)
        return user_data

    def load_building_data(self):
        building_data_source = "path/to/building_data.json"
        with open(building_data_source, "r") as file:
            building_data = json.load(file)
        return building_data

    def load_service_request_schema(self):
        service_request_data_source = "path/to/service_request_data.json"
        with open(service_request_data_source, "r") as file:
            service_request_data = json.load(file)
        return service_request_data