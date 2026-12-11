class Patient:

    def __init__(self, patient_id, first_name, last_name, ward_id, status='Monitored'):
        self.patient_id = patient_id
        self.first_name = first_name
        self.last_name = last_name
        self.ward_id = ward_id
        self.status = status

    @property

    def patient_id(self):
        return self._patient_id

    @patient_id.setter

    def patient_id(self, value):
        if int(value) <= 0:
            raise ValueError('patient_id must be positive')
        self._patient_id = int(value)

    @property

    def first_name(self):
        return self._first_name

    @first_name.setter

    def first_name(self, value):
        if not value or len(value) > 50:
            raise ValueError('first_name is required and must be <= 50 characters')
        self._first_name = value.strip()

    @property

    def last_name(self):
        return self._last_name

    @last_name.setter

    def last_name(self, value):
        if not value or len(value) > 50:
            raise ValueError('last_name is required and must be <= 50 characters')
        self._last_name = value.strip()

    @property

    def ward_id(self):
        return self._ward_id

    @ward_id.setter

    def ward_id(self, value):
        self._ward_id = int(value)

    @property

    def status(self):
        return self._status

    @status.setter

    def status(self, value):
        self._status = value

    @property

    def full_name(self):
        return f'{self.first_name} {self.last_name}'
