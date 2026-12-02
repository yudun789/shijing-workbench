import struct
import unittest
from xml.etree import ElementTree as ET

from production_premiere_layers import Graphics, index, read_project, replace_payload
from production_premiere_masks import (
    MASK_TEMPLATE, PEN_MASK_TYPE, active_mask, add_mask, binary,
    decode_pen_path, parameters, verify_mask, write_value,
)


class NativePenMaskTest(unittest.TestCase):
    def setUp(self):
        self.root=ET.Element('PremiereData')
        self.writer=Graphics(self.root)
        self.box={'shape':'rounded','x':1400,'y':565,'w':404,'h':404,'radius':74.8}

    def chain(self,box):
        chain=ET.SubElement(self.root,'VideoComponentChain')
        ET.SubElement(chain,'DefaultOpacity').text='true'
        ET.SubElement(chain,'ComponentChain')
        add_mask(self.writer,chain,box,1)
        return chain

    def test_decodes_native_fixture_and_generated_path_for_each_shape(self):
        donor=read_project(MASK_TEMPLATE)
        objects=index(donor)
        sample=active_mask(objects[donor.get('opacity')],objects)
        self.assertEqual(len(decode_pen_path(binary(parameters(sample,objects)[7]))),8)
        identities=set()
        for shape,radius,vertices,byte_count in [('ellipse',0,4,134),('rounded',74.8,8,246),('rect',0,4,134)]:
            with self.subTest(shape=shape):
                box={**self.box,'shape':shape,'radius':radius}
                chain=self.chain(box)
                evidence=verify_mask(chain,index(self.root),box,1)
                self.assertEqual(evidence['type'],PEN_MASK_TYPE)
                self.assertEqual(evidence['path_bytes'],byte_count)
                self.assertEqual(len(evidence['decoded_vertices']),vertices)
                self.assertEqual(evidence['declared_vector_bytes'],byte_count-13)
                identities.add(evidence['tracker_uuid'])
        self.assertEqual(len(identities),3)

    def test_rejects_previous_generic_mask_header_and_incomplete_native_bytes(self):
        chain=self.chain(self.box)
        objects=index(self.root)
        evidence=verify_mask(chain,objects,self.box,1)
        param=objects[evidence['path_parameter']]
        payload=param.find('StartKeyframeValue')
        data=binary(param)
        old=bytearray(data)
        old[9]=0x79
        replace_payload(payload,old)
        with self.assertRaisesRegex(ValueError,'声明长度'):
            verify_mask(chain,objects,self.box,1)
        replace_payload(payload,data[:-1])
        with self.assertRaisesRegex(ValueError,'实际字节长度'):
            verify_mask(chain,objects,self.box,1)
        bad_vertex=bytearray(data)
        struct.pack_into('<f',bad_vertex,25,float('nan'))
        replace_payload(payload,bad_vertex)
        with self.assertRaisesRegex(ValueError,'无效控制点'):
            verify_mask(chain,objects,self.box,1)
        replace_payload(payload,data)
        mask=objects[evidence['mask_component']]
        write_value(parameters(mask,objects)[22],0)
        with self.assertRaisesRegex(ValueError,'参数回读不符'):
            verify_mask(chain,objects,self.box,1)
