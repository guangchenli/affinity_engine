module word(input [1:0] A, input [1:0] B, input [4:0] C, output [5:0] R);
  assign R = A*B + C;
endmodule
